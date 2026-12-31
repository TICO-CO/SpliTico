#!/usr/bin/env python3
"""Launcher-agnostic toolkit for Legacy4J + Splitscreen Co-op on Forge 1.12.2.

Commands:
  bootstrap   Download and verify the pinned jars into work/mods/.
  install     Create a Prism instance or populate any Forge 1.12.2 game directory.
  doctor      Check Java 8, pinned jars, controllers, and a target installation.
  map-controller  Interactive wizard: build an SDL mapping for the connected pad.
  launch      Launch the Prism instance.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
PACK = json.loads((ROOT / "pack.json").read_text())
CACHE = ROOT / "work" / "mods"
DEFAULT_PRISM_NAME = "Legacy Split 1.12.2"
MARKER = ".mcsplit-instance"
MANAGED_JARS = (
    "Legacy4J-*.jar",
    "!mixinbooter-*.jar",
    "_MixinBootstrap-*.jar",
    "splitscreen-co-op-*.jar",
    "controller-coop-*.jar",
    "legacysplitbridge-*.jar",
)

# Overrides merged into config/legacy4j.properties. Legacy4J's own controller
# handler must stay off: Splitscreen Co-op drives every pad.
LEGACY4J_PRESET = {"controllerSupport": "false"}

# Controller bindings merged into config/splitscreen-client.cfg.
# Legacy4J's console crafting screen is opened by its own keybind
# (legacy.key.crafting, default C); Splitscreen Co-op only emulates vanilla keys.
# Bind X (tap) to it for every player and move swap-hands off X.
SPLITSCREEN_PRESET: dict[str, str] = {}
for _player in range(1, 5):
    SPLITSCREEN_PRESET[f"player{_player}.bindings.swap_hands"] = "DPAD_LEFT"
    SPLITSCREEN_PRESET[f"player{_player}.advancedControls"] = "X;TAP;bind:legacy.key.crafting"

# Splitscreen Co-op's SDL backend gives real analog gamepad support. Generic
# pads (e.g. DragonRise 0079:0006) need an SDL mapping; controllerdb.txt supplies it.
CONTROLLERDB = ROOT / "controllerdb.txt"
DEFAULT_JVM_ARGS = ("-Dsplitscreen.sdl=on",)
JINPUT_JVM_ARGS = ("-Dsplitscreen.sdl=off",)
MANAGED_SDL_ARGS = {"-Dsplitscreen.sdl=off", "-Dsplitscreen.sdl=on", "-Dsplitscreen.sdl=auto"}


def prism_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "PrismLauncher"


def sha512(path: Path) -> str:
    digest = hashlib.sha512()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sdl_mappings() -> list[str]:
    if not CONTROLLERDB.is_file():
        return []
    return [line.strip() for line in CONTROLLERDB.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def sdl_config() -> str:
    return "\n".join(sdl_mappings())


def bootstrap(verbose: bool = True) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for mod in PACK["mods"]:
        dest = CACHE / mod["file"]
        if dest.is_file() and sha512(dest) == mod["sha512"]:
            if verbose:
                print(f"ok      {mod['name']} {mod['version']} (cached)")
            continue
        if verbose:
            print(f"fetch   {mod['name']} {mod['version']} -> {dest.name}")
        if mod.get("local"):
            source = ROOT / mod["local"]
            if not source.is_file():
                raise RuntimeError(f"local jar missing: {source}")
            shutil.copy2(source, dest)
        else:
            request = Request(mod["url"], headers={"User-Agent": "Mozilla/5.0"})
            tmp = dest.with_name(dest.name + ".part")
            try:
                with urlopen(request, timeout=120) as response, tmp.open("wb") as handle:
                    shutil.copyfileobj(response, handle)
                tmp.replace(dest)
            finally:
                tmp.unlink(missing_ok=True)
        actual = sha512(dest)
        if actual != mod["sha512"]:
            dest.unlink(missing_ok=True)
            raise RuntimeError(f"sha512 mismatch for {mod['name']}: {actual}")
        if verbose:
            print(f"ok      {mod['name']} {mod['version']}")


def java8_path() -> Path | None:
    candidates = []
    if os.environ.get("JAVA8_HOME"):
        candidates.append(Path(os.environ["JAVA8_HOME"]) / "bin" / "java")
    candidates += [
        prism_dir() / "java" / "jre-legacy" / "bin" / "java",
        Path("/home/prism/java/jre-legacy/bin/java"),
    ]
    for candidate in candidates:
        if candidate.is_file() and "1.8." in java_version(candidate):
            return candidate
    return None


def java_version(java: Path) -> str:
    try:
        result = subprocess.run([str(java), "-version"], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stderr + result.stdout


def remove_managed_jars(mods_dir: Path) -> None:
    if not mods_dir.is_dir():
        return
    for pattern in MANAGED_JARS:
        for old in mods_dir.glob(pattern):
            if old.is_file():
                old.unlink()


def install_mods(mods_dir: Path) -> None:
    mods_dir.mkdir(parents=True, exist_ok=True)
    remove_managed_jars(mods_dir)
    for mod in PACK["mods"]:
        source = CACHE / mod["file"]
        if not source.is_file() or sha512(source) != mod["sha512"]:
            raise RuntimeError(f"missing or corrupt cached jar: {mod['file']} (run bootstrap)")
        shutil.copy2(source, mods_dir / mod["file"])


def merge_properties(path: Path, preset: dict[str, str]) -> None:
    """Set keys in a Java .properties file, keeping any unrelated user values."""
    lines = path.read_text().splitlines() if path.is_file() else []
    pending = dict(preset)
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith(("#", "!")) and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                output.append(f"{key}={pending.pop(key)}")
                continue
        output.append(line)
    if output and output[-1].strip():
        output.append("")
    output += [f"{key}={value}" for key, value in pending.items()]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(output) + "\n")


def install_legacy4j_config(config_dir: Path) -> None:
    merge_properties(config_dir / "legacy4j.properties", LEGACY4J_PRESET)
    merge_properties(config_dir / "splitscreen-client.cfg", SPLITSCREEN_PRESET)


def mmc_pack() -> dict:
    forge = PACK["forge"]
    return {
        "components": [
            {
                "cachedName": "LWJGL 2",
                "cachedVersion": "2.9.4-nightly-20150209",
                "cachedVolatile": True,
                "dependencyOnly": True,
                "uid": "org.lwjgl",
                "version": "2.9.4-nightly-20150209",
            },
            {
                "cachedName": "Minecraft",
                "cachedRequires": [{"suggests": "2.9.4-nightly-20150209", "uid": "org.lwjgl"}],
                "cachedVersion": "1.12.2",
                "important": True,
                "uid": "net.minecraft",
                "version": "1.12.2",
            },
            {
                "cachedConflicts": [{"equals": "1.12.2", "uid": "net.minecraft"}],
                "cachedName": "Forge",
                "cachedRequires": [{"equals": "1.12.2", "uid": "net.minecraft"}],
                "cachedVersion": forge,
                "uid": "net.minecraftforge",
                "version": forge,
            },
        ],
        "formatVersion": 1,
    }


def cfg_quote(value: str) -> str:
    """Format a value as a QSettings/Qt INI quoted string."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def parse_env_value(raw: str) -> dict[str, str]:
    """Parse instance.cfg Env=, either quoted JSON (QSettings) or raw JSON."""
    raw = raw.strip()
    try:
        decoded = json.loads(raw)
        if isinstance(decoded, str):
            decoded = json.loads(decoded)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(decoded, dict):
        return {}
    return {str(k): str(v) for k, v in decoded.items()}


def instance_cfg(name: str, java: Path, jvm_args: tuple[str, ...], env: dict[str, str]) -> str:
    lines = [
        "[General]",
        "AutomaticJava=false",
        "ConfigVersion=1.3",
        "InstanceType=OneSix",
        f"JavaPath={java}",
        "JavaSignature=a60f4dbb5a7716d2ab11413b455c8deb66277a34",
        "JavaVendor=Oracle Corporation",
        "JavaVersion=1.8.0_202",
        "OverrideJavaArgs=true",
        f"JvmArgs={' '.join(jvm_args)}",
        "OverrideJavaLocation=true",
        "OverrideMemory=true",
        "MinMemAlloc=1024",
        "MaxMemAlloc=4096",
    ]
    if env:
        lines += ["OverrideEnv=true", f"Env={cfg_quote(json.dumps(env, separators=(',', ':')))}"]
    lines += [
        f"name={name}",
        "totalTimePlayed=0",
        f"uuid={uuid.uuid4().hex}",
        "",
    ]
    return "\n".join(lines)


def update_cfg_settings(cfg_path: Path, jvm_args: tuple[str, ...], env_updates: dict[str, str | None]) -> None:
    """Keep an existing instance.cfg, syncing managed JVM args and environment."""
    lines = cfg_path.read_text().splitlines() if cfg_path.is_file() else []
    start = next((i for i, l in enumerate(lines) if l.strip() == "[General]"), None)
    if start is None:
        lines = ["[General]"] + lines
        start = 0
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    general = lines[start + 1:end]

    env: dict[str, str] = {}
    for line in general:
        key, sep, value = line.partition("=")
        if key == "Env" and sep:
            env = parse_env_value(value)
            break
    for key, value in env_updates.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = value

    managed_keys = {"JvmArgs", "OverrideJavaArgs", "Env", "OverrideEnv"}
    general = [line for line in general if line.partition("=")[0] not in managed_keys]
    while general and not general[-1].strip():
        general.pop()
    general.append("OverrideJavaArgs=true")
    general.append(f"JvmArgs={' '.join(jvm_args)}")
    if env:
        general.append("OverrideEnv=true")
        general.append(f"Env={cfg_quote(json.dumps(env, separators=(',', ':')))}")
    lines[start + 1:end] = general
    cfg_path.write_text("\n".join(lines) + "\n")


def install_prism(name: str, force: bool, use_jinput: bool = False, mods_only: bool = False) -> Path:
    base = prism_dir()
    if not (base / "instances").is_dir():
        raise RuntimeError(f"PrismLauncher data directory not found: {base}")
    instance = base / "instances" / name
    exists = instance.exists()
    if exists and not (instance / MARKER).is_file() and not force:
        raise RuntimeError(f"instance already exists and was not created by this tool: {instance}")
    jvm_args = JINPUT_JVM_ARGS if use_jinput else DEFAULT_JVM_ARGS
    mapping = sdl_config()
    env_updates: dict[str, str | None] = {"SDL_GAMECONTROLLERCONFIG": None if use_jinput else mapping}
    game = instance / "minecraft"
    if not mods_only:
        java = java8_path()
        if java is None:
            raise RuntimeError("Java 8 not found; set JAVA8_HOME to a Java 8 install")
        instance.mkdir(parents=True, exist_ok=True)
        cfg = instance / "instance.cfg"
        if (instance / MARKER).is_file() and cfg.is_file() and not force:
            update_cfg_settings(cfg, jvm_args, env_updates)
        else:
            env = {k: v for k, v in env_updates.items() if v is not None}
            cfg.write_text(instance_cfg(name, java, jvm_args, env))
        (instance / "mmc-pack.json").write_text(json.dumps(mmc_pack(), indent=4) + "\n")
        (instance / MARKER).write_text("managed by mcsplit.py\n")
    game.mkdir(parents=True, exist_ok=True)
    install_mods(game / "mods")
    install_legacy4j_config(game / "config")
    print(f"installed Prism instance: {instance}")
    print(f"  mods:   {game / 'mods'}")
    print(f"  config: {game / 'config' / 'legacy4j.properties'} (controllerSupport=false)")
    if use_jinput:
        print("  sdl:    off (-Dsplitscreen.sdl=off; JInput fallback, generic pad names, no analog UI)")
    else:
        print(f"  sdl:    on (-Dsplitscreen.sdl=on; {len(sdl_mappings())} SDL mapping(s) from controllerdb.txt)")
    print(f"launch:  prismlauncher --launch '{name}'")
    return game


def install_dir(target: Path, use_jinput: bool = False) -> Path:
    target = target.expanduser().resolve()
    if not target.is_dir():
        raise RuntimeError(f"game directory does not exist: {target}")
    install_mods(target / "mods")
    install_legacy4j_config(target / "config")
    print(f"installed into game directory: {target}")
    print("  Forge 1.12.2 and Java 8 must be selected in the launcher.")
    if use_jinput:
        print("  Add JVM argument: -Dsplitscreen.sdl=off (JInput fallback)")
    else:
        print("  Set environment variable SDL_GAMECONTROLLERCONFIG to the lines in controllerdb.txt")
        print("  (or launch through a wrapper that exports it). SDL backend stays on.")
    return target


def find_controllers() -> list[dict]:
    devs = Path("/proc/bus/input/devices")
    if not devs.is_file():
        return []
    mapped_guids = {line.split(",", 1)[0].strip().lower() for line in sdl_mappings()}
    controllers = []
    for block in devs.read_text().split("\n\n"):
        fields = dict(re.findall(r"^([NIH]): (.*)$", block, re.M))
        name = fields.get("N", "").strip()
        if name.startswith("Name="):
            name = name[5:]
        name = name.strip().strip('"')
        handlers = fields.get("H", "").strip()
        if handlers.startswith("Handlers="):
            handlers = handlers[len("Handlers="):]
        if not name:
            continue
        looks_like_pad = bool(re.search(r"\bjs\d+\b", handlers))
        if not looks_like_pad:
            continue
        info = fields.get("I", "")
        ident = dict(re.findall(r"(Bus|Vendor|Product|Version)=([0-9a-fA-F]+)", info))
        guid = ""
        if len(ident) == 4:
            le16 = lambda value: (lambda s: s[2:4] + s[0:2])(f"{value:04x}")
            guid = (f"{le16(int(ident['Bus'], 16))}0000{le16(int(ident['Vendor'], 16))}0000"
                    f"{le16(int(ident['Product'], 16))}0000{le16(int(ident['Version'], 16))}0000")
        controllers.append({
            "name": name.strip(),
            "handlers": handlers.strip(),
            "guid": guid,
            "mapped": guid.lower() in mapped_guids if guid else False,
        })
    return controllers


def sdl3_lib() -> ctypes.CDLL:
    """Load the SDL3 build bundled inside Splitscreen Co-op (same one the game uses)."""
    dest = ROOT / "work" / "sdl3" / "libSDL3.so"
    if not dest.is_file():
        mod = next(m for m in PACK["mods"] if m["name"].lower().startswith("splitscreen"))
        jar = CACHE / mod["file"]
        if not jar.is_file():
            raise RuntimeError("Splitscreen Co-op jar missing; run ./mcsplit.py bootstrap")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(jar) as archive:
            dest.write_bytes(archive.read("natives/linux-x64/libSDL3.so"))
        dest.chmod(0o755)
    sdl = ctypes.CDLL(str(dest))
    sdl.SDL_Init.argtypes = [ctypes.c_uint]
    sdl.SDL_Init.restype = ctypes.c_int
    sdl.SDL_Quit.argtypes = []
    sdl.SDL_GetError.restype = ctypes.c_char_p
    sdl.SDL_UpdateJoysticks.argtypes = []
    sdl.SDL_GetJoysticks.argtypes = [ctypes.POINTER(ctypes.c_int)]
    sdl.SDL_GetJoysticks.restype = ctypes.POINTER(ctypes.c_uint32)
    sdl.SDL_free.argtypes = [ctypes.c_void_p]
    sdl.SDL_GetJoystickNameForID.argtypes = [ctypes.c_uint32]
    sdl.SDL_GetJoystickNameForID.restype = ctypes.c_char_p
    sdl.SDL_OpenJoystick.argtypes = [ctypes.c_uint32]
    sdl.SDL_OpenJoystick.restype = ctypes.c_void_p
    sdl.SDL_CloseJoystick.argtypes = [ctypes.c_void_p]
    sdl.SDL_GetJoystickAxis.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickAxis.restype = ctypes.c_int16
    sdl.SDL_GetJoystickButton.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickButton.restype = ctypes.c_bool
    sdl.SDL_GetJoystickHat.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickHat.restype = ctypes.c_uint8
    sdl.SDL_AddGamepadMapping.argtypes = [ctypes.c_char_p]
    sdl.SDL_AddGamepadMapping.restype = ctypes.c_int
    sdl.SDL_IsGamepad.argtypes = [ctypes.c_uint32]
    sdl.SDL_IsGamepad.restype = ctypes.c_bool
    return sdl


def sdl_joysticks(sdl: ctypes.CDLL) -> list[tuple[int, str]]:
    count = ctypes.c_int(0)
    ptr = sdl.SDL_GetJoysticks(ctypes.byref(count))
    try:
        ids = [ptr[i] for i in range(count.value)] if ptr else []
    finally:
        if ptr:
            sdl.SDL_free(ptr)
    return [(i, (sdl.SDL_GetJoystickNameForID(i) or b"").decode(errors="replace")) for i in ids]


def save_sdl_mapping(guid: str, line: str) -> None:
    lines = CONTROLLERDB.read_text().splitlines() if CONTROLLERDB.is_file() else []
    replaced = False
    for index, existing in enumerate(lines):
        stripped = existing.strip()
        if stripped and not stripped.startswith("#") and stripped.split(",", 1)[0].lower() == guid.lower():
            lines[index] = line
            replaced = True
            break
    if not replaced:
        lines.append(line)
    CONTROLLERDB.write_text("\n".join(lines) + "\n")


def check_mappings() -> None:
    sdl = sdl3_lib()
    mappings = sdl_mappings()
    if not mappings:
        raise RuntimeError("controllerdb.txt has no mappings")
    if not sdl.SDL_Init(0x200 | 0x2000 | 0x4000):
        raise RuntimeError(f"SDL_Init failed: {sdl.SDL_GetError().decode()!r}")
    try:
        failed = 0
        for line in mappings:
            result = sdl.SDL_AddGamepadMapping(line.encode())
            label = line.split(",", 2)[:2]
            if result < 0:
                failed += 1
                print(f"FAIL    {', '.join(label)}: {sdl.SDL_GetError().decode()}")
            else:
                print(f"ok      {', '.join(label)} (mapping #{result})")
        if failed:
            sys.exit(1)
    finally:
        sdl.SDL_Quit()


def map_controller(guid_override: str | None = None) -> None:
    """Interactive wizard: press each control, emit an SDL3 mapping line."""
    sdl = sdl3_lib()
    if not sdl.SDL_Init(0x200 | 0x2000 | 0x4000):
        raise RuntimeError(f"SDL_Init failed: {sdl.SDL_GetError().decode()!r}")
    js = None
    try:
        pads = sdl_joysticks(sdl)
        if not pads:
            raise RuntimeError("no controller found; connect the controller and retry")
        for index, (jid, name) in enumerate(pads, 1):
            print(f"{index}. {name} (id {jid})")
        choice = 1
        if len(pads) > 1:
            raw = input("Controller number [1]: ").strip() or "1"
            choice = int(raw)
        jid, name = pads[choice - 1]
        normalized = lambda s: re.sub(r"\s+", " ", s).strip().lower()
        info = next((c for c in find_controllers() if normalized(c["name"]) == normalized(name)), None)
        guid = (guid_override or (info or {}).get("guid") or "").lower()
        if not guid:
            raise RuntimeError("could not derive the SDL GUID; pass --guid <32 hex chars>")
        js = sdl.SDL_OpenJoystick(jid)
        if not js:
            raise RuntimeError(f"SDL_OpenJoystick failed: {sdl.SDL_GetError().decode()}")

        def snapshot() -> list[int]:
            return [sdl.SDL_GetJoystickAxis(js, i) for i in range(8)]

        sdl.SDL_UpdateJoysticks()
        base = snapshot()
        used_buttons: set[int] = set()

        def wait(prompt: str, check, timeout: float = 20.0):
            print(f"  {prompt} ... ", end="", flush=True)
            started = time.monotonic()
            while time.monotonic() - started < timeout:
                sdl.SDL_UpdateJoysticks()
                result = check()
                if result is not None:
                    print("ok")
                    # wait for release so the next prompt starts clean
                    release_deadline = time.monotonic() + 3.0
                    while time.monotonic() < release_deadline:
                        sdl.SDL_UpdateJoysticks()
                        if check() is None:
                            break
                        time.sleep(0.02)
                    return result
                time.sleep(0.01)
            raise RuntimeError(f"timed out waiting for: {prompt}")

        def capture_axis(prompt: str, axis_positive_normal: bool) -> str:
            current = list(base)
            def moved():
                current[:] = snapshot()
                best = max(range(8), key=lambda i: abs(current[i] - base[i]))
                delta = current[best] - base[best]
                if abs(delta) > 12000:
                    return best, delta
                return None
            axis, delta = wait(prompt, moved)
            # For sticks: "up" should read negative, "right" positive. For triggers:
            # released should read low/min, pressed high/max.
            normal = (delta > 0) == axis_positive_normal
            return f"a{axis}" + ("" if normal else "~")

        def capture_button(prompt: str) -> int:
            def pressed():
                for i in range(16):
                    if i not in used_buttons and sdl.SDL_GetJoystickButton(js, i):
                        return i
                return None
            button = wait(prompt, pressed)
            used_buttons.add(button)
            return button

        def capture_direction(prompt: str, mask: int) -> str:
            def active():
                if sdl.SDL_GetJoystickHat(js, 0) & mask:
                    return "hat"
                for i in range(16):
                    if i not in used_buttons and sdl.SDL_GetJoystickButton(js, i):
                        return f"button:{i}"
                return None
            result = wait(prompt, active)
            if result == "hat":
                return f"h0.{mask}"
            button = int(result.split(":")[1])
            used_buttons.add(button)
            return f"b{button}"

        print("Press the requested control on the controller (20s per step).")
        leftx = capture_axis("Hold LEFT stick fully RIGHT", True)
        lefty = capture_axis("Hold LEFT stick fully UP", False)
        rightx = capture_axis("Hold RIGHT stick fully RIGHT", True)
        righty = capture_axis("Hold RIGHT stick fully UP", False)
        buttons = {}
        for logical, label in [
            ("a", "Press A / Cross"), ("b", "Press B / Circle"),
            ("x", "Press X / Square"), ("y", "Press Y / Triangle"),
            ("back", "Press Back / Select / Share"), ("start", "Press Start / Options"),
            ("leftshoulder", "Press LB / L1"), ("rightshoulder", "Press RB / R1"),
            ("leftstick", "Press LEFT stick (L3)"), ("rightstick", "Press RIGHT stick (R3)"),
        ]:
            buttons[logical] = capture_button(label)

        def capture_trigger(prompt: str) -> str:
            # Triggers may be buttons or axes; detect which one changes.
            def pressed():
                for i in range(16):
                    if i not in used_buttons and sdl.SDL_GetJoystickButton(js, i):
                        return ("b", i)
                current = snapshot()
                best = max(range(8), key=lambda i: abs(current[i] - base[i]))
                if abs(current[best] - base[best]) > 12000:
                    return ("a", best, current[best] - base[best])
                return None
            result = wait(prompt, pressed)
            if result[0] == "b":
                used_buttons.add(result[1])
                return f"b{result[1]}"
            return f"a{result[1]}" + ("" if result[2] > 0 else "~")

        lefttrigger = capture_trigger("Press and hold LEFT trigger fully (LT / L2)")
        righttrigger = capture_trigger("Press and hold RIGHT trigger fully (RT / R2)")
        dpad = {
            "dpup": capture_direction("Press D-pad UP", 0x01),
            "dpdown": capture_direction("Press D-pad DOWN", 0x04),
            "dpleft": capture_direction("Press D-pad LEFT", 0x08),
            "dpright": capture_direction("Press D-pad RIGHT", 0x02),
        }
        fields = [
            f"a:b{buttons['a']}", f"b:b{buttons['b']}", f"x:b{buttons['x']}", f"y:b{buttons['y']}",
            f"back:b{buttons['back']}", f"start:b{buttons['start']}",
            f"leftshoulder:b{buttons['leftshoulder']}", f"rightshoulder:b{buttons['rightshoulder']}",
            f"lefttrigger:{lefttrigger}", f"righttrigger:{righttrigger}",
            f"leftstick:b{buttons['leftstick']}", f"rightstick:b{buttons['rightstick']}",
            f"leftx:{leftx}", f"lefty:{lefty}", f"rightx:{rightx}", f"righty:{righty}",
            f"dpup:{dpad['dpup']}", f"dpdown:{dpad['dpdown']}",
            f"dpleft:{dpad['dpleft']}", f"dpright:{dpad['dpright']}",
        ]
        clean_name = normalized(name).title().replace("Usb", "USB")
        mapping = f"{guid},{clean_name},{','.join(fields)},platform:Linux,"
        result = sdl.SDL_AddGamepadMapping(mapping.encode())
        if result < 0:
            raise RuntimeError(f"SDL rejected the generated mapping: {sdl.SDL_GetError().decode()}")
        save_sdl_mapping(guid, mapping)
        print("\nSaved mapping to controllerdb.txt:")
        print(mapping)
        print("Apply it with: ./mcsplit.py install --prism --no-bootstrap")
    finally:
        if js:
            sdl.SDL_CloseJoystick(js)
        sdl.SDL_Quit()


def doctor(target: str | None, name: str) -> None:
    problems = 0
    print("== Java 8")
    java = java8_path()
    if java:
        print(f"ok      {java}")
    else:
        print("ERROR   Java 8 not found (set JAVA8_HOME)")
        problems += 1

    print("== Pinned jars (work/mods)")
    for mod in PACK["mods"]:
        path = CACHE / mod["file"]
        if path.is_file() and sha512(path) == mod["sha512"]:
            print(f"ok      {mod['name']} {mod['version']}")
        else:
            print(f"missing {mod['name']} {mod['version']} ({mod['file']})")
            problems += 1

    print("== Controllers")
    controllers = find_controllers()
    if controllers:
        for controller in controllers:
            status = "in controllerdb" if controller["mapped"] else "not in controllerdb (SDL built-in mapping may still apply)"
            print(f"found   {controller['name']} [{controller['handlers']}] guid={controller['guid'] or '?'} ({status})")
    else:
        print("none    no controller detected")
    if len(controllers) < 3:
        print(f"note    {len(controllers)} controller(s) detected; Splitscreen Co-op supports up to 4")

    game: Path | None = None
    if target == "prism":
        instance = prism_dir() / "instances" / name
        game = instance / "minecraft"
        if not (instance / MARKER).is_file():
            print(f"note    no mcsplit Prism instance named {name!r}")
        cfg = instance / "instance.cfg"
        if cfg.is_file():
            text = cfg.read_text()
            env_value = next((line.partition("=")[2] for line in text.splitlines() if line.startswith("Env=")), "")
            env = parse_env_value(env_value)
            has_mapping = bool(env.get("SDL_GAMECONTROLLERCONFIG"))
            if re.search(r"^JvmArgs=.*-Dsplitscreen\.sdl=off", text, re.M):
                print("note    JVM arg -Dsplitscreen.sdl=off (JInput fallback: generic pad, not real gamepad support)")
            elif re.search(r"^JvmArgs=.*-Dsplitscreen\.sdl=on", text, re.M):
                print("ok      JVM arg -Dsplitscreen.sdl=on (SDL gamepad backend)")
                if has_mapping:
                    count = len(env["SDL_GAMECONTROLLERCONFIG"].splitlines())
                    print(f"ok      SDL_GAMECONTROLLERCONFIG set ({count} mapping(s))")
                else:
                    print("warn    SDL_GAMECONTROLLERCONFIG missing; generic pads will be rejected")
                    problems += 1
            else:
                print("warn    -Dsplitscreen.sdl=on not set (re-run install)")
    elif target:
        game = Path(target).expanduser().resolve()
    if game is not None:
        print(f"== Target {game}")
        mods_dir = game / "mods"
        for mod in PACK["mods"]:
            path = mods_dir / mod["file"]
            if path.is_file() and sha512(path) == mod["sha512"]:
                print(f"ok      {mod['name']} {mod['version']}")
            else:
                print(f"missing {mod['name']} ({mod['file']})")
                problems += 1
        props = game / "config" / "legacy4j.properties"
        if props.is_file() and re.search(r"^controllerSupport=false$", props.read_text(), re.M):
            print("ok      Legacy4J controller handler disabled")
        else:
            print("warn    Legacy4J controllerSupport=false not set in config/legacy4j.properties")
        log = game / "logs" / "latest.log"
        if log.is_file():
            lines = log.read_text(errors="replace").splitlines()
            bad = [line for line in lines if re.search(r"\b(FATAL|ERROR)\b", line)
                   and "FML appears to be missing any signature data" not in line]
            split_lines = [line for line in lines if "[Splitscreen Co-op]" in line and
                           re.search(r"controller|Controllers", line, re.I)]
            print(f"== latest.log ({len(lines)} lines, {len(bad)} error lines)")
            for line in split_lines[-8:]:
                print("  " + line[:200])
            no_layout = [line for line in lines if "SDL has no button layout" in line]
            for line in no_layout:
                print("  WARN " + line[line.find("Controller"):][:180])
            if no_layout:
                print("  fix: run ./mcsplit.py map-controller (or ./mcsplit.py install --prism --jinput)")
            for line in bad[-8:]:
                print("  " + line[:200])
        else:
            print("note    no logs/latest.log yet (instance has not been launched)")
    print("== Result")
    print("ok" if problems == 0 else f"{problems} problem(s)")
    if problems:
        sys.exit(1)


def launch(name: str) -> None:
    exe = shutil.which("prismlauncher") or shutil.which("PrismLauncher")
    if not exe:
        raise RuntimeError("prismlauncher not found in PATH")
    instance = prism_dir() / "instances" / name
    if not instance.is_dir():
        raise RuntimeError(f"instance not found: {instance}")
    if sdl_config():
        os.environ["SDL_GAMECONTROLLERCONFIG"] = sdl_config()
    os.execv(exe, [exe, "--launch", name])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("bootstrap", help="download and verify pinned jars into work/mods")

    install = sub.add_parser("install", help="install mods and config")
    target = install.add_mutually_exclusive_group(required=True)
    target.add_argument("--prism", nargs="?", const=DEFAULT_PRISM_NAME, metavar="NAME",
                        help=f"create/update a Prism instance (default: {DEFAULT_PRISM_NAME!r})")
    target.add_argument("--dir", metavar="GAME_DIR", help="install into an existing Forge 1.12.2 game directory")
    install.add_argument("--force", action="store_true", help="adopt/overwrite an existing Prism instance")
    install.add_argument("--no-bootstrap", action="store_true", help="skip downloading/verifying jars first")
    install.add_argument("--jinput", action="store_true",
                         help="use Splitscreen Co-op's old JInput backend instead of SDL (not real gamepad support)")

    doc = sub.add_parser("doctor", help="check environment and installation")
    doc_target = doc.add_mutually_exclusive_group()
    doc_target.add_argument("--prism", nargs="?", const=DEFAULT_PRISM_NAME, metavar="NAME")
    doc_target.add_argument("--dir", metavar="GAME_DIR")

    run = sub.add_parser("launch", help="launch the Prism instance")
    run.add_argument("--prism", nargs="?", const=DEFAULT_PRISM_NAME, metavar="NAME")

    mapper = sub.add_parser("map-controller", help="interactive SDL mapping wizard for a connected controller")
    mapper.add_argument("--check", action="store_true", help="validate controllerdb.txt with SDL3 and exit")
    mapper.add_argument("--guid", help="override the SDL GUID (32 hex chars)")

    args = parser.parse_args()
    try:
        if args.command == "bootstrap":
            bootstrap()
        elif args.command == "install":
            if not args.no_bootstrap:
                bootstrap()
            if args.prism is not None:
                install_prism(args.prism, args.force, use_jinput=args.jinput)
            else:
                install_dir(Path(args.dir), use_jinput=args.jinput)
        elif args.command == "doctor":
            if args.prism is not None:
                doctor("prism", args.prism)
            elif args.dir:
                doctor(args.dir, DEFAULT_PRISM_NAME)
            else:
                doctor(None, DEFAULT_PRISM_NAME)
        elif args.command == "map-controller":
            if args.check:
                check_mappings()
            else:
                map_controller(args.guid)
        elif args.command == "launch":
            launch(args.prism or DEFAULT_PRISM_NAME)
    except (RuntimeError, OSError, EOFError, KeyboardInterrupt) as exc:
        print(f"\nerror: {exc}" if str(exc) else "\naborted", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
