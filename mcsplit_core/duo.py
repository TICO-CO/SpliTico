"""Single normal Minecraft instance with in-game split-screen controller joining."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import sys
from pathlib import Path

from .config import (
    DEFAULT_DUO_BASE,
    DEFAULT_PRISM_NAME,
    DUO_SERVER_DIR,
    MARKER,
    PACK,
    ROOT,
    sdl_mappings,
)
from .controllers import find_controllers
from .device_config import (
    DEVICE_CONFIG_NAME,
    assignment_errors,
    read_device_config,
)
from .install import SPLIT_CONFIG_PROPERTIES, SPLIT_SCREEN_CONFIG, install_split_prism, java8_path
from .launch import find_prism_launcher, require_prism_launcher
from .targets import Target, find_tlauncher_command, prism_instance_dir
from .util import bootstrap, read_json, read_text, write_text


RETIRED_SPLIT_NAME = f"OLD - {DEFAULT_PRISM_NAME}"
LAUNCHER_NAME = "minecraft-duo"


def _client_pids(instance: Path) -> list[int]:
    game = (instance / "minecraft").resolve()
    pids: list[int] = []
    proc = Path("/proc")
    if not proc.is_dir():
        return pids
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if (entry / "cwd").resolve() != game:
                continue
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue
        cmd = raw.split(b"\0")
        exe = Path(cmd[0].decode(errors="replace")).name.lower()
        if "java" in exe:
            pids.append(int(entry.name))
    return pids


def _stop_instance_clients(instance: Path, timeout: float = 15.0) -> bool:
    pids = _client_pids(instance)
    if not pids:
        return False
    import signal
    import time
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    alive = pids
    while time.monotonic() < deadline:
        alive = []
        for pid in pids:
            try:
                os.kill(pid, 0)
            except OSError:
                continue
            alive.append(pid)
        if not alive:
            return True
        time.sleep(0.2)
    for pid in alive:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return True


def unretire_legacy_split() -> None:
    """Bring the old split-screen instance back under its normal name."""
    main = prism_instance_dir(DEFAULT_PRISM_NAME)
    if main is not None:
        return
    retired = prism_instance_dir(RETIRED_SPLIT_NAME)
    if retired is None:
        return
    target = retired.with_name(DEFAULT_PRISM_NAME)
    if target.exists():
        return
    retired.rename(target)
    cfg = target / "instance.cfg"
    if cfg.is_file():
        lines = read_text(cfg).splitlines()
        lines = [
            f"name={DEFAULT_PRISM_NAME}" if line.startswith("name=") else line
            for line in lines
        ]
        write_text(cfg, "\n".join(lines) + "\n")
    print(f"restored split-screen instance: {DEFAULT_PRISM_NAME!r}")


def retire_legacy_split() -> None:
    """Legacy helper kept for compatibility: retire the old managed split instance."""
    old = prism_instance_dir(DEFAULT_PRISM_NAME)
    if old is None or not (old / MARKER).is_file():
        return
    retired = old.with_name(RETIRED_SPLIT_NAME)
    if retired.exists():
        print(f"old split instance already retired: {retired.name}")
        return
    old.rename(retired)
    cfg = retired / "instance.cfg"
    if cfg.is_file():
        lines = read_text(cfg).splitlines()
        lines = [
            f"name={RETIRED_SPLIT_NAME}" if line.startswith("name=") else line
            for line in lines
        ]
        write_text(cfg, "\n".join(lines) + "\n")
    print(f"retired old split instance: {old.name!r} -> {RETIRED_SPLIT_NAME!r}")


def _usercache(path: Path) -> dict[str, str]:
    data = read_json(path)
    if not isinstance(data, list):
        return {}
    result: dict[str, str] = {}
    for entry in data:
        if isinstance(entry, dict) and entry.get("name") and entry.get("uuid"):
            result[str(entry["name"])] = str(entry["uuid"])
    return result


def _split_character_names(instance: Path) -> list[str]:
    props = instance / "minecraft" / "config" / "splitscreen-characters.properties"
    if not props.is_file():
        return []
    for line in read_text(props).splitlines():
        if line.startswith("characters="):
            return [name.strip() for name in line.partition("=")[2].split(",") if name.strip()]
    return []


def migrate_server_world(
    base: str = DEFAULT_DUO_BASE,
    dest_name: str = "Duo World",
    force: bool = False,
) -> None:
    """Copy the shared dedicated world into a singleplayer save and map P1/P2 data."""
    source = DUO_SERVER_DIR / "world"
    instance = prism_instance_dir(base)
    if instance is None or not source.is_dir():
        return
    game = instance / "minecraft"
    dest = game / "saves" / dest_name
    if dest.exists():
        if not force:
            return
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)

    source_names = _usercache(DUO_SERVER_DIR / "usercache.json")
    instance_names = _usercache(game / "usercache.json")
    characters = _split_character_names(instance)
    character_lower = {name.lower() for name in characters}

    host_uuid = None
    for name, uid in instance_names.items():
        if name.lower() in character_lower:
            continue
        if not name.lower().startswith("player"):
            host_uuid = uid
            break
    if host_uuid is None:
        for name, uid in instance_names.items():
            if name.lower() not in character_lower:
                host_uuid = uid
                break
    secondary_uuid = instance_names.get(characters[0]) if characters else None

    src_playerdata = source / "playerdata"
    dst_playerdata = dest / "playerdata"
    dst_playerdata.mkdir(parents=True, exist_ok=True)
    if "Player1" in source_names and host_uuid:
        p1 = src_playerdata / f"{source_names['Player1']}.dat"
        if p1.is_file():
            shutil.copy2(p1, dst_playerdata / f"{host_uuid}.dat")
    if "Player2" in source_names and secondary_uuid:
        p2 = src_playerdata / f"{source_names['Player2']}.dat"
        if p2.is_file():
            shutil.copy2(p2, dst_playerdata / f"{secondary_uuid}.dat")
    print(f"copied shared world to singleplayer save: {dest}")


def install_duo_launcher() -> Path:
    """Create the one-click launcher that opens the normal modded game."""
    wrapper = Path.home() / ".local" / "bin" / LAUNCHER_NAME
    script = (
        "#!/bin/sh\n"
        f"cd {shlex.quote(str(ROOT))} || exit 1\n"
        "mkdir -p work\n"
        "log=work/duo-launch.log\n"
        f"{shlex.quote(sys.executable)} -u ./mcsplit.py launch \"$@\" >> \"$log\" 2>&1\n"
        "status=$?\n"
        "if [ \"$status\" -ne 0 ]; then\n"
        "  msg=$(tail -n 3 \"$log\" | tr '\\n' ' ')\n"
        "  if command -v notify-send >/dev/null 2>&1; then\n"
        "    notify-send -u critical 'Minecraft Duo' \"$msg\"\n"
        "  else\n"
        "    printf '%s\\n' \"$msg\" >&2\n"
        "  fi\n"
        "fi\n"
        "exit \"$status\"\n"
    )
    write_text(wrapper, script)
    wrapper.chmod(0o755)
    data_home = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")).expanduser()
    desktop = data_home / "applications" / "minecraft-duo.desktop"
    exec_path = f'"{wrapper}"' if " " in str(wrapper) else str(wrapper)
    write_text(
        desktop,
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Minecraft Duo\n"
        "Comment=Launch Minecraft normally; extra controllers press Start to join\n"
        f"Exec={exec_path}\n"
        "Icon=minecraft\n"
        "Terminal=false\n"
        "Categories=Game;\n"
        "StartupNotify=false\n",
    )
    return desktop


def setup_duo(
    base: str = DEFAULT_DUO_BASE,
    force: bool = False,
    no_bootstrap: bool = False,
    controller_slots: list[dict] | None = None,
) -> None:
    require_prism_launcher()
    if not no_bootstrap:
        bootstrap()
    unretire_legacy_split()
    existing = prism_instance_dir(base)
    data_dir = existing.parent.parent if existing is not None else None
    install_split_prism(base, force=force, data_dir=data_dir)
    migrate_server_world(base)
    desktop = install_duo_launcher()
    controllers = find_controllers()
    print()
    print(f"split-screen instance ready: {base!r}")
    if controllers:
        print("controllers detected:")
        for controller in controllers:
            print(f"  {controller.get('sdl_name') or controller['name']} guid={controller.get('guid') or '?'}")
    else:
        print("warn: no controller detected; keyboard can be assigned to a screen")
    game = prism_instance_dir(base) / "minecraft"
    screens, _aliases = read_device_config(game)
    print("screen devices (config/mcsplit-devices.properties):")
    for key in ("screen1", "screen2"):
        print(f"  {key} = {screens.get(key, '(missing)')}")
    print("launch normally; press START on screen 2's assigned device to join")
    print(f"launcher installed: {desktop}")
    print(f"command-line shortcut: {Path.home() / '.local' / 'bin' / LAUNCHER_NAME}")


def launch_duo(
    base: str = DEFAULT_DUO_BASE,
    offline_names: tuple[str, ...] | None = (),
    output_name: str | None = None,
    controller_slots: list[dict] | None = None,
) -> None:
    setup_duo(base, no_bootstrap=False)
    unretire_legacy_split()
    instance = prism_instance_dir(base)
    if instance is None:
        raise RuntimeError(f"Prism instance not found: {base}")
    pids = _client_pids(instance)
    if pids:
        print("Minecraft is already running")
        return
    launcher = require_prism_launcher()
    command = [*launcher, "--launch", base]
    print("launching normal Minecraft instance:", " ".join(command))
    sys.stdout.flush()
    os.execvpe(command[0], command, os.environ.copy())


def _check_split_instance(name: str) -> int:
    print(f"== Split-screen instance {name!r}")
    instance = prism_instance_dir(name)
    if instance is None:
        print(f"ERROR   Prism instance not found: {name}")
        return 1
    problems = 0
    game = instance / "minecraft"
    for mod in PACK["mods"]:
        path = game / "mods" / mod["file"]
        if path.is_file():
            print(f"ok      {mod['name']} {mod['version']}")
        else:
            print(f"missing {mod['name']} ({mod['file']})")
            problems += 1
    props_path = game / "config" / "legacy4j.properties"
    props = read_text(props_path) if props_path.is_file() else ""
    if re.search(r"^controllerSupport=false$", props, re.M):
        print("ok      Legacy4J controllerSupport=false (bridge controls pads per player)")
    else:
        print("ERROR   controllerSupport=false missing in config/legacy4j.properties")
        problems += 1
    if re.search(r"^selectedControllerName=PS3$", props, re.M):
        print("ok      selectedControllerName=PS3")
    else:
        print("warn    selectedControllerName=PS3 not set in config/legacy4j.properties")
    split_path = game / "config" / "splitscreen-client.cfg"
    split = read_text(split_path) if split_path.is_file() else ""
    if re.search(r"^player1Controller\s*=\s*true$", split, re.M):
        print("ok      Splitscreen player1Controller=true")
    else:
        print("ERROR   player1Controller=true missing in config/splitscreen-client.cfg")
        problems += 1
    if re.search(r"^splitDirection\s*=\s*HORIZONTAL$", split, re.M):
        print("ok      splitDirection=HORIZONTAL")
    else:
        print("ERROR   splitDirection=HORIZONTAL missing in config/splitscreen-client.cfg")
        problems += 1
    cfg = read_text(instance / "instance.cfg") if (instance / "instance.cfg").is_file() else ""
    if "-Dsplitscreen.sdl=on" in cfg:
        print("ok      SDL controller backend enabled")
    else:
        print("ERROR   -Dsplitscreen.sdl=on missing from instance.cfg")
        problems += 1
    device_path = game / "config" / DEVICE_CONFIG_NAME
    screens, _aliases = read_device_config(game)
    device_errors = assignment_errors(screens, find_controllers())
    if device_path.is_file():
        print(
            "ok      screen devices: "
            f"screen1={screens.get('screen1', '(missing)')}, "
            f"screen2={screens.get('screen2', '(missing)')}"
        )
    else:
        print(f"ERROR   missing config/{DEVICE_CONFIG_NAME}")
        problems += 1
    for error in device_errors:
        if "not connected" in error:
            print(f"warn    {error}")
        else:
            print(f"ERROR   {error}")
            problems += 1
    if re.search(r"^player[12]\.controller\s*=\s*id:", split, re.M):
        print("ERROR   splitscreen-client.cfg has fixed id:sdl controller mapping (must be auto)")
        problems += 1
    else:
        print("ok      no fixed id:sdl mappings in splitscreen-client.cfg")
    if (game / "saves" / "Duo World").is_dir():
        print("ok      save 'Duo World' present")
    return problems


def doctor_duo(base: str = DEFAULT_DUO_BASE) -> int:
    problems = 0
    print("== Launcher")
    if find_prism_launcher() is not None:
        print("ok      PrismLauncher")
    elif find_tlauncher_command() is not None:
        print("ERROR   TLauncher detected, but this mode requires PrismLauncher")
        problems += 1
    else:
        print("ERROR   no supported launcher found (PrismLauncher or TLauncher)")
        problems += 1
    print("== Controllers")
    controllers = find_controllers()
    for controller in controllers:
        print(
            f"found   {controller.get('sdl_name') or controller['name']} "
            f"guid={controller['guid'] or '?'}"
        )
    if not controllers:
        print("ERROR   no controller detected")
        problems += 1
    names = " ".join(
        (controller.get("sdl_name") or controller.get("name") or "").lower()
        for controller in controllers
    )
    if "ps3" not in names and "playstation" not in names:
        print("warn    PS3 controller not detected (Player 1 controller)")
    if "dragonrise" not in names:
        print("warn    DragonRise controller not detected (Player 2 controller)")
    print(f"ok      {len(sdl_mappings())} mapping(s) in controllerdb.txt")
    if java8_path() is None:
        print("ERROR   Java 8 not found (set JAVA8_HOME)")
        problems += 1
    problems += _check_split_instance(base)
    print("== Result")
    print("ok" if problems == 0 else f"{problems} problem(s)")
    return problems
