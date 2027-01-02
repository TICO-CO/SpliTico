"""Static paths, pinned mod data and config presets."""

from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK = json.loads((ROOT / "pack.json").read_text(encoding="utf-8"))
WORK = ROOT / "work"
CACHE = WORK / "mods"
STATE_FILE = WORK / "target.json"
DUO_CONTROLLERS_FILE = WORK / "duo-controllers.json"
CONTROLLERDB = ROOT / "controllerdb.txt"

DEFAULT_PRISM_NAME = "Legacy Split 1.12.2"
DEFAULT_DUO_BASE = DEFAULT_PRISM_NAME
DUO_P2_SUFFIX = " P2"
PRISM_FLATPAK_ID = "org.prismlauncher.PrismLauncher"
MARKER = ".mcsplit-instance"

# Legacy split-screen mode: one normal game with per-controller players.
DUO_EXCLUDED_MODS = {"Splitscreen Co-op", "Legacy Splitscreen Bridge"}
DUO_JVM_ARGS = ("-Dlegacy.backgroundControllerInput=true",)
DUO_OFFLINE_NAMES = ("Player1", "Player2")
DUO_CONTROLLER_NAMES = ("PS3", "DragonRise")
DUO_SERVER_PORT = 25565
DUO_SERVER_DIR = WORK / "duo-server"

MANAGED_JARS = (
    "Legacy4J-*.jar",
    "!mixinbooter-*.jar",
    "_MixinBootstrap-*.jar",
    "splitscreen-co-op-*.jar",
    "controller-coop-*.jar",
    "legacysplitbridge-*.jar",
)

# Overrides merged into config/legacy4j.properties. Legacy4J's own controller
# handler must stay off: the bridge feeds Legacy4J's console controller UI.
LEGACY4J_PRESET = {"controllerSupport": "false"}

# Controller bindings merged into config/splitscreen-client.cfg.
# Legacy4J's crafting screen is opened by its own keybind
# (legacy.key.crafting, default C); Splitscreen Co-op only emulates vanilla keys.
# Bind X (tap) to it for every player and move swap-hands off X.
SPLITSCREEN_PRESET: dict[str, str] = {}
for _player in range(1, 5):
    SPLITSCREEN_PRESET[f"player{_player}.bindings.swap_hands"] = "DPAD_LEFT"
    SPLITSCREEN_PRESET[f"player{_player}.advancedControls"] = "X;TAP;bind:legacy.key.crafting"

# Splitscreen Co-op's SDL backend gives real analog gamepad support. Generic
# pads (e.g. DragonRise 0079:0006) need an SDL mapping; controllerdb.txt supplies it.
DEFAULT_JVM_ARGS = ("-Dsplitscreen.sdl=on",)
JINPUT_JVM_ARGS = ("-Dsplitscreen.sdl=off",)
MANAGED_SDL_ARGS = {"-Dsplitscreen.sdl=off", "-Dsplitscreen.sdl=on", "-Dsplitscreen.sdl=auto"}


def sdl_mappings() -> list[str]:
    if not CONTROLLERDB.is_file():
        return []
    return [
        line.strip()
        for line in CONTROLLERDB.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def sdl_config() -> str:
    return "\n".join(sdl_mappings())


def _xdg_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")).expanduser()


def prism_data_dirs() -> list[Path]:
    """Candidate PrismLauncher data directories, most specific first."""
    candidates: list[Path] = []
    if os.environ.get("PRISM_DIR"):
        candidates.append(Path(os.environ["PRISM_DIR"]).expanduser())
    candidates += [
        _xdg_data_home() / "PrismLauncher",
        Path.home() / ".var" / "app" / PRISM_FLATPAK_ID / "data" / "PrismLauncher",
        Path.home() / "PrismLauncher",
    ]
    unique: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve() if candidate.exists() else candidate
        if resolved not in unique:
            unique.append(resolved)
    return unique


def prism_dir() -> Path:
    """Default Prism data dir; uses PRISM_DIR when set."""
    if os.environ.get("PRISM_DIR"):
        return Path(os.environ["PRISM_DIR"]).expanduser()
    for candidate in prism_data_dirs():
        if (candidate / "instances").is_dir():
            return candidate
    return _xdg_data_home() / "PrismLauncher"


def tlauncher_dirs() -> list[Path]:
    """Candidate TLauncher game directories."""
    candidates: list[Path] = []
    if os.environ.get("TLAUNCHER_DIR"):
        candidates.append(Path(os.environ["TLAUNCHER_DIR"]).expanduser())
    candidates += [Path.home() / ".minecraft", Path.home() / "minecraft"]
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def default_tlauncher_dir() -> Path:
    return Path(os.environ.get("TLAUNCHER_DIR", Path.home() / ".minecraft")).expanduser()
