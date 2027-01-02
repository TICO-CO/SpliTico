"""Installation into Prism, TLauncher and generic Forge game directories."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import uuid
from pathlib import Path

from .config import (
    CACHE,
    DEFAULT_JVM_ARGS,
    DUO_CONTROLLER_NAMES,
    DUO_EXCLUDED_MODS,
    DUO_JVM_ARGS,
    JINPUT_JVM_ARGS,
    LEGACY4J_PRESET,
    MANAGED_JARS,
    MARKER,
    PACK,
    SPLITSCREEN_PRESET,
    prism_data_dirs,
    prism_dir,
    sdl_config,
    sdl_mappings,
    tlauncher_dirs,
)
from .device_config import write_device_config
from .util import merge_properties, read_text, sha512, write_json, write_text

JAVA8_MARKER = "1.8."


def java_version(java: Path) -> str:
    try:
        result = subprocess.run(
            [str(java), "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stderr + result.stdout


def java8_path(tlauncher_dir: Path | None = None) -> Path | None:
    candidates: list[Path] = []
    if os.environ.get("JAVA8_HOME"):
        candidates.append(Path(os.environ["JAVA8_HOME"]).expanduser() / "bin" / "java")
    if os.environ.get("JAVA_HOME"):
        candidates.append(Path(os.environ["JAVA_HOME"]).expanduser() / "bin" / "java")
    for base in prism_data_dirs():
        candidates.append(base / "java" / "jre-legacy" / "bin" / "java")
    if tlauncher_dir is not None:
        candidates += [
            tlauncher_dir / "jre" / "bin" / "java",
            tlauncher_dir / "runtime" / "jre-x64" / "bin" / "java",
        ]
    for base in tlauncher_dirs():
        candidates += [base / "jre" / "bin" / "java", base / "runtime" / "bin" / "java"]
    which_java = shutil.which("java")
    if which_java:
        candidates.append(Path(which_java))
    seen: set[Path] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.is_file() and JAVA8_MARKER in java_version(candidate):
            return candidate
    return None


def remove_managed_jars(mods_dir: Path) -> None:
    if not mods_dir.is_dir():
        return
    for pattern in MANAGED_JARS:
        for old in mods_dir.glob(pattern):
            if old.is_file():
                old.unlink()


def duo_mods() -> list[dict]:
    return list(PACK["mods"])


def install_mods(mods_dir: Path, mods: list[dict] | None = None) -> None:
    mods_dir.mkdir(parents=True, exist_ok=True)
    remove_managed_jars(mods_dir)
    for mod in PACK["mods"] if mods is None else mods:
        source = CACHE / mod["file"]
        if not source.is_file() or sha512(source) != mod["sha512"]:
            raise RuntimeError(f"missing or corrupt cached jar: {mod['file']} (run bootstrap)")
        shutil.copy2(source, mods_dir / mod["file"])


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
    decoded: object = raw
    try:
        for _ in range(3):
            if not isinstance(decoded, str):
                break
            decoded = json.loads(decoded)
    except json.JSONDecodeError:
        return {}
    if not isinstance(decoded, dict):
        return {}
    return {str(key): str(value) for key, value in decoded.items()}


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


def update_cfg_settings(
    cfg_path: Path, jvm_args: tuple[str, ...], env_updates: dict[str, str | None]
) -> None:
    """Keep an existing instance.cfg, syncing managed JVM args and environment."""
    lines = read_text(cfg_path).splitlines() if cfg_path.is_file() else []
    start = next((index for index, line in enumerate(lines) if line.strip() == "[General]"), None)
    if start is None:
        lines = ["[General]"] + lines
        start = 0
    end = next(
        (
            index
            for index in range(start + 1, len(lines))
            if lines[index].lstrip().startswith("[")
        ),
        len(lines),
    )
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
    write_text(cfg_path, "\n".join(lines) + "\n")


def install_prism(
    name: str,
    force: bool,
    use_jinput: bool = False,
    data_dir: Path | None = None,
) -> Path:
    base = data_dir.expanduser() if data_dir is not None else prism_dir()
    if not (base / "instances").is_dir():
        raise RuntimeError(f"PrismLauncher data directory not found: {base}")
    instance = base / "instances" / name
    exists = instance.exists()
    is_managed = (instance / MARKER).is_file()
    if exists and not is_managed and not force:
        raise RuntimeError(f"instance already exists and was not created by this tool: {instance}")
    jvm_args = JINPUT_JVM_ARGS if use_jinput else DEFAULT_JVM_ARGS
    env_updates: dict[str, str | None] = {
        "SDL_GAMECONTROLLERCONFIG": None if use_jinput else sdl_config()
    }
    game = instance / "minecraft"
    java = java8_path()
    if java is None:
        raise RuntimeError("Java 8 not found; set JAVA8_HOME to a Java 8 install")
    instance.mkdir(parents=True, exist_ok=True)
    cfg = instance / "instance.cfg"
    if is_managed and cfg.is_file() and not force:
        update_cfg_settings(cfg, jvm_args, env_updates)
    else:
        env = {key: value for key, value in env_updates.items() if value is not None}
        write_text(cfg, instance_cfg(name, java, jvm_args, env))
    write_json(instance / "mmc-pack.json", mmc_pack())
    write_text(instance / MARKER, "managed by mcsplit.py\n")
    game.mkdir(parents=True, exist_ok=True)
    install_mods(game / "mods")
    install_legacy4j_config(game / "config")
    print(f"installed Prism instance: {instance}")
    print(f"  mods:   {game / 'mods'}")
    print(f"  config: {game / 'config' / 'legacy4j.properties'} (controllerSupport=false)")
    if use_jinput:
        print("  sdl:    off (-Dsplitscreen.sdl=off; JInput fallback, generic pad names, no analog UI)")
    else:
        print(
            f"  sdl:    on (-Dsplitscreen.sdl=on; {len(sdl_mappings())} SDL mapping(s) "
            "from controllerdb.txt)"
        )
    return game




def ensure_duo_options(options_path: Path) -> None:
    """Keep the window from opening the pause menu when it loses focus."""
    lines = read_text(options_path).splitlines() if options_path.is_file() else []
    found = False
    output = []
    for line in lines:
        if line.startswith("pauseOnLostFocus:"):
            output.append("pauseOnLostFocus:false")
            found = True
        else:
            output.append(line)
    if not found:
        output.append("pauseOnLostFocus:false")
    write_text(options_path, "\n".join(output) + "\n")

def install_duo_prism(
    name: str,
    controller_index: int,
    controller_name: str | None = None,
    force: bool = False,
    data_dir: Path | None = None,
) -> Path:
    """Install a Legacy4J-only Prism instance bound to one controller index."""
    base = data_dir.expanduser() if data_dir is not None else prism_dir()
    if not (base / "instances").is_dir():
        raise RuntimeError(f"PrismLauncher data directory not found: {base}")
    instance = base / "instances" / name
    exists = instance.exists()
    is_managed = (instance / MARKER).is_file()
    if exists and not is_managed and not force:
        raise RuntimeError(f"instance already exists and was not created by this tool: {instance}")
    game = instance / "minecraft"
    java = java8_path()
    if java is None:
        raise RuntimeError("Java 8 not found; set JAVA8_HOME to a Java 8 install")
    instance.mkdir(parents=True, exist_ok=True)
    cfg = instance / "instance.cfg"
    env_updates: dict[str, str | None] = {
        "SDL_GAMECONTROLLERCONFIG": None,
        "SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS": "1",
    }
    if is_managed and cfg.is_file() and not force:
        update_cfg_settings(cfg, DUO_JVM_ARGS, env_updates)
    else:
        env = {key: value for key, value in env_updates.items() if value is not None}
        write_text(cfg, instance_cfg(name, java, DUO_JVM_ARGS, env))
    write_json(instance / "mmc-pack.json", mmc_pack())
    write_text(instance / MARKER, "managed by mcsplit.py\nduo=1\n")
    game.mkdir(parents=True, exist_ok=True)
    install_mods(game / "mods", duo_mods())
    ensure_duo_options(game / "options.txt")
    merge_properties(
        game / "config" / "legacy4j.properties",
        {
            "controllerSupport": "true",
            "selectedController": str(controller_index),
            "selectedControllerName": controller_name or DUO_CONTROLLER_NAMES[controller_index],
            "controllerInvertLeftX": "false",
            "controllerInvertLeftY": "false",
        },
    )
    print(f"installed duo Prism instance: {instance}")
    print(f"  controller: {controller_name or DUO_CONTROLLER_NAMES[controller_index]!r}")
    print("  controllerSupport=true (Legacy4J native input)")
    return game

SPLIT_CONFIG_PROPERTIES = {
    "controllerSupport": "false",
    "selectedController": "0",
    "selectedControllerName": "PS3",
    "controllerInvertLeftX": "false",
    "controllerInvertLeftY": "false",
}
SPLIT_SCREEN_CONFIG = {
    "splitDirection": "HORIZONTAL",
    "screenOrder": "1234",
    "player1Controller": "true",
    "player1Keyboard": "false",
    "otherPlayerSounds": "true",
    "player1.controller": "auto",
    "player2.controller": "auto",
}


def install_split_prism(
    name: str = "Legacy Split 1.12.2",
    force: bool = False,
    data_dir: Path | None = None,
) -> Path:
    """Install one normal Prism instance with the split-screen mod stack."""
    game = install_prism(name, force, use_jinput=False, data_dir=data_dir)
    instance_cfg_path = game.parent / "instance.cfg"
    update_cfg_settings(
        instance_cfg_path,
        ("-Dsplitscreen.sdl=on", "-Dlegacy.backgroundControllerInput=true"),
        {"SDL_GAMECONTROLLERCONFIG": sdl_config()},
    )
    ensure_duo_options(game / "options.txt")
    merge_properties(game / "config" / "legacy4j.properties", SPLIT_CONFIG_PROPERTIES)
    merge_properties(game / "config" / "splitscreen-client.cfg", SPLIT_SCREEN_CONFIG)
    assignments = write_device_config(game)
    print(f"  split:  {game / 'config' / 'splitscreen-client.cfg'} (horizontal)")
    print(
        "  devices: screen1="
        f"{assignments.get('screen1')}, screen2={assignments.get('screen2')} "
        f"({game / 'config' / 'mcsplit-devices.properties'})"
    )
    return game


def has_forge_1122(game_dir: Path) -> bool:
    versions = game_dir / "versions"
    if versions.is_dir():
        for entry in versions.iterdir():
            name = entry.name.lower()
            if entry.is_dir() and "1.12.2" in name and "forge" in name:
                return True
    forge_lib = game_dir / "libraries" / "net" / "minecraftforge" / "forge"
    if forge_lib.is_dir():
        for entry in forge_lib.iterdir():
            if entry.name.startswith("1.12.2-"):
                return True
    return False


def _write_dir_marker(game_dir: Path, kind: str) -> None:
    write_text(game_dir / MARKER, f"managed by mcsplit.py\nkind={kind}\n")


def install_dir(target: Path, use_jinput: bool = False) -> Path:
    target = target.expanduser().resolve()
    if not target.is_dir():
        raise RuntimeError(f"game directory does not exist: {target}")
    install_mods(target / "mods")
    install_legacy4j_config(target / "config")
    _write_dir_marker(target, "dir")
    print(f"installed into game directory: {target}")
    print("  Forge 1.12.2 and Java 8 must be selected in the launcher.")
    if use_jinput:
        print("  Add JVM argument: -Dsplitscreen.sdl=off (JInput fallback)")
    else:
        print("  Launch through your launcher with SDL_GAMECONTROLLERCONFIG set, or use Prism/TLauncher support.")
    return target


def install_tlauncher(game_dir: Path, use_jinput: bool = False) -> Path:
    game_dir = game_dir.expanduser().resolve()
    if not game_dir.is_dir():
        raise RuntimeError(
            f"TLauncher game directory not found: {game_dir} "
            "(run TLauncher once or pass --tlauncher DIR)"
        )
    install_mods(game_dir / "mods")
    install_legacy4j_config(game_dir / "config")
    _write_dir_marker(game_dir, "tlauncher")
    print(f"installed into TLauncher game directory: {game_dir}")
    if has_forge_1122(game_dir):
        print("  Forge 1.12.2 detected")
    else:
        print("  WARN Forge 1.12.2 not detected. In TLauncher, add/select Forge 1.12.2, then rerun setup.")
    print("  Select Java 8 in TLauncher; no JVM argument is needed (SDL defaults to auto on Linux).")
    if use_jinput:
        print("  JInput fallback selected: launch without SDL_GAMECONTROLLERCONFIG.")
    else:
        print("  Launch with ./mcsplit.py launch so SDL_GAMECONTROLLERCONFIG is inherited by Minecraft.")
    return game_dir


def verify_cached_mods() -> list[str]:
    """Return descriptions of missing/corrupt cached mods."""
    missing = []
    for mod in PACK["mods"]:
        path = CACHE / mod["file"]
        if not path.is_file() or sha512(path) != mod["sha512"]:
            missing.append(f"{mod['name']} {mod['version']} ({mod['file']})")
    return missing
