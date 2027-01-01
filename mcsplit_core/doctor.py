"""Environment and installation diagnostics."""

from __future__ import annotations

import re
from pathlib import Path

from .config import DEFAULT_PRISM_NAME, MARKER, PACK, sdl_mappings
from .controllers import find_controllers
from .install import has_forge_1122, java8_path, parse_env_value, verify_cached_mods
from .session import detect_display_session
from .targets import Target, find_tlauncher_command, prism_instance_dir
from .util import read_text, sha512


def _check_display_session() -> int:
    print("== Display session")
    session = detect_display_session()
    if session.kind == "x11":
        print(f"ok      {session.label()}")
    elif session.kind == "wayland-xwayland":
        print(f"ok      {session.label()}")
        print("note    Minecraft 1.12.2 uses LWJGL2/X11 through XWayland")
    elif session.kind == "wayland-no-xwayland":
        print("ERROR   Wayland session without XWayland (DISPLAY is unset)")
        print("        Minecraft 1.12.2/LWJGL2 needs XWayland; enable it or use an X11 session")
        return 1
    elif session.kind == "x11-no-display":
        print("ERROR   X11 session without DISPLAY")
        return 1
    else:
        print("ERROR   no display detected (DISPLAY is unset)")
        print("        run from an X11 or Wayland-with-XWayland desktop session")
        return 1
    return 0


def _check_controllers() -> None:
    print("== Controllers")
    controllers = find_controllers()
    if controllers:
        for controller in controllers:
            if controller["mapped"]:
                status = "in controllerdb"
            else:
                status = "not in controllerdb (SDL built-in mapping may still apply)"
            print(
                f"found   {controller['name']} [{controller['handlers']}] "
                f"guid={controller['guid'] or '?'} ({status})"
            )
    else:
        print("none    no controller detected")
    if len(controllers) < 3:
        print(
            f"note    {len(controllers)} controller(s) detected; "
            "Splitscreen Co-op supports up to 4"
        )


def _check_mods_and_config(game: Path) -> int:
    problems = 0
    mods_dir = game / "mods"
    for mod in PACK["mods"]:
        path = mods_dir / mod["file"]
        if path.is_file() and sha512(path) == mod["sha512"]:
            print(f"ok      {mod['name']} {mod['version']}")
        else:
            print(f"missing {mod['name']} ({mod['file']})")
            problems += 1
    props = game / "config" / "legacy4j.properties"
    if props.is_file() and re.search(r"^controllerSupport=false$", read_text(props), re.M):
        print("ok      Legacy4J controller handler disabled")
    else:
        print("warn    Legacy4J controllerSupport=false not set in config/legacy4j.properties")
        problems += 1
    log = game / "logs" / "latest.log"
    if log.is_file():
        lines = read_text(log).splitlines()
        bad = [
            line
            for line in lines
            if re.search(r"\b(FATAL|ERROR)\b", line)
            and "FML appears to be missing any signature data" not in line
        ]
        split_lines = [
            line
            for line in lines
            if "[Splitscreen Co-op]" in line and re.search(r"controller|Controllers", line, re.I)
        ]
        print(f"== latest.log ({len(lines)} lines, {len(bad)} error lines)")
        for line in split_lines[-8:]:
            print("  " + line[:200])
        no_layout = [line for line in lines if "SDL has no button layout" in line]
        for line in no_layout:
            print("  WARN " + line[line.find("Controller"):][:180])
        if no_layout:
            print("  fix: run ./mcsplit.py map-controller, then ./mcsplit.py setup --no-bootstrap")
        for line in bad[-8:]:
            print("  " + line[:200])
    else:
        print("note    no logs/latest.log yet (instance has not been launched)")
    return problems


def _check_prism(target: Target, name: str) -> tuple[int, Path | None]:
    print(f"== Target Prism instance {name!r}")
    problems = 0
    instance = prism_instance_dir(name)
    if instance is None:
        print(f"ERROR   Prism instance not found: {name}")
        return 1, None
    if not (instance / MARKER).is_file():
        print("note    instance was not created by mcsplit.py")
    cfg = instance / "instance.cfg"
    game = instance / "minecraft"
    if cfg.is_file():
        text = read_text(cfg)
        env_value = next(
            (line.partition("=")[2] for line in text.splitlines() if line.startswith("Env=")),
            "",
        )
        env = parse_env_value(env_value)
        has_mapping = bool(env.get("SDL_GAMECONTROLLERCONFIG"))
        if re.search(r"^JvmArgs=.*-Dsplitscreen\.sdl=off", text, re.M):
            print("note    JVM arg -Dsplitscreen.sdl=off (JInput fallback: generic pad, no analog UI)")
        elif re.search(r"^JvmArgs=.*-Dsplitscreen\.sdl=on", text, re.M):
            print("ok      JVM arg -Dsplitscreen.sdl=on (SDL gamepad backend)")
            if has_mapping:
                count = len(env["SDL_GAMECONTROLLERCONFIG"].splitlines())
                print(f"ok      SDL_GAMECONTROLLERCONFIG set ({count} mapping(s))")
            else:
                print("warn    SDL_GAMECONTROLLERCONFIG missing; generic pads will be rejected")
                problems += 1
        else:
            print("warn    -Dsplitscreen.sdl=on not set (Linux auto still uses SDL; rerun setup)")
            if not has_mapping:
                print("warn    SDL_GAMECONTROLLERCONFIG missing; generic pads will be rejected")
                problems += 1
    else:
        print("warn    instance.cfg missing")
        problems += 1
    if not target.jinput:
        print(f"ok      {len(sdl_mappings())} SDL mapping(s) in controllerdb.txt")
    return problems, game


def _check_tlauncher(target: Target) -> tuple[int, Path | None]:
    print("== Target TLauncher")
    problems = 0
    game = target.game_dir()
    if not game.is_dir():
        print(f"ERROR   TLauncher game directory not found: {game}")
        return 1, None
    print(f"ok      game directory {game}")
    if has_forge_1122(game):
        print("ok      Forge 1.12.2 detected")
    else:
        print("warn    Forge 1.12.2 not detected")
        print("        add/select Forge 1.12.2 in TLauncher, then rerun ./mcsplit.py setup")
        problems += 1
    command = find_tlauncher_command(target.launcher_cmd, game)
    if command:
        print(f"ok      launcher command: {' '.join(command)}")
    else:
        print("warn    TLauncher executable not found")
        print('        pass --launcher-cmd "..." to launch, or start TLauncher manually')
        problems += 1
    if target.jinput:
        print("note    JInput fallback selected; launch leaves SDL_GAMECONTROLLERCONFIG unset")
    else:
        print("ok      ./mcsplit.py launch passes SDL_GAMECONTROLLERCONFIG to TLauncher")
        print("note    no JVM argument needed: Splitscreen Co-op defaults to SDL on Linux")
    return problems, game


def _check_dir(target: Target) -> tuple[int, Path | None]:
    print("== Target game directory")
    problems = 0
    game = target.game_dir()
    if not game.is_dir():
        print(f"ERROR   game directory not found: {game}")
        return 1, None
    print(f"ok      {game}")
    print("note    generic game directories are not auto-launched; use your launcher")
    if not target.jinput:
        print("note    set SDL_GAMECONTROLLERCONFIG from controllerdb.txt when launching")
    return problems, game


def doctor(target: Target | None) -> int:
    """Print diagnostics; return the number of problems found."""
    problems = _check_display_session()

    print("== Java 8")
    tlauncher = target.kind == "tlauncher" if target is not None else False
    java = java8_path(target.game_dir() if tlauncher and target is not None else None)
    if java:
        print(f"ok      {java}")
    elif tlauncher:
        print("note    Java 8 not auto-detected; select Java 8 in TLauncher's settings")
    else:
        print("ERROR   Java 8 not found (set JAVA8_HOME)")
        problems += 1

    print("== Pinned jars (work/mods)")
    missing_cache = verify_cached_mods()
    for mod in PACK["mods"]:
        if any(item.startswith(f"{mod['name']} {mod['version']}") for item in missing_cache):
            print(f"missing {mod['name']} {mod['version']} ({mod['file']})")
            problems += 1
        else:
            print(f"ok      {mod['name']} {mod['version']}")

    _check_controllers()

    game = None
    if target is None:
        print("== Target")
        print("note    no saved/detected target; run ./mcsplit.py setup")
    elif target.kind == "prism":
        target_problems, game = _check_prism(target, target.name or DEFAULT_PRISM_NAME)
        problems += target_problems
    elif target.kind == "tlauncher":
        target_problems, game = _check_tlauncher(target)
        problems += target_problems
    else:
        target_problems, game = _check_dir(target)
        problems += target_problems

    if game is not None:
        print(f"== Installed files ({game})")
        problems += _check_mods_and_config(game)

    print("== Result")
    print("ok" if problems == 0 else f"{problems} problem(s)")
    return problems
