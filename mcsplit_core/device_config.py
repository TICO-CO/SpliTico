"""Explicit controller/keyboard assignment for each split-screen viewport."""

from __future__ import annotations

import re
from pathlib import Path

from .config import CONTROLLERDB
from .controllers import find_controllers
from .util import read_text, write_text

DEVICE_CONFIG_NAME = "mcsplit-devices.properties"
SCREEN_KEYS = ("screen1", "screen2", "screen3", "screen4")
GUID_RE = re.compile(r"^[0-9a-fA-F]{32}$")


def _display_name(controller: dict) -> str:
    return controller.get("sdl_name") or controller.get("name") or ""


def _is_ps3(controller: dict) -> bool:
    text = f"{controller.get('sdl_name') or ''} {controller.get('name') or ''}".lower()
    return "ps3" in text or "playstation" in text


def _is_dragonrise(controller: dict) -> bool:
    text = f"{controller.get('sdl_name') or ''} {controller.get('name') or ''}".lower()
    return "dragonrise" in text


def default_assignments(controllers: list[dict] | None = None) -> dict[str, str]:
    controllers = find_controllers() if controllers is None else controllers
    usable = [c for c in controllers if c.get("guid")]
    assignments: dict[str, str] = {}
    used: set[int] = set()

    def pick(predicate) -> None:
        for index, controller in enumerate(usable):
            if index in used or not predicate(controller):
                continue
            if "screen1" not in assignments:
                assignments["screen1"] = f"controller:{controller['guid'].lower()}"
            elif "screen2" not in assignments:
                assignments["screen2"] = f"controller:{controller['guid'].lower()}"
            else:
                return
            used.add(index)
            return

    pick(_is_ps3)
    pick(_is_dragonrise)
    for index in range(len(usable)):
        if len(assignments) >= 2:
            break
        if index in used:
            continue
        key = "screen1" if "screen1" not in assignments else "screen2"
        assignments[key] = f"controller:{usable[index]['guid'].lower()}"
        used.add(index)

    keyboard_used = any(value.lower() == "keyboard" for value in assignments.values())
    for key in ("screen1", "screen2"):
        if key in assignments:
            continue
        if not keyboard_used:
            assignments[key] = "keyboard"
            keyboard_used = True
        else:
            assignments[key] = "none"
    return assignments


def parse_device_config(text: str) -> tuple[dict[str, str], dict[str, str]]:
    screens: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()
        if key in SCREEN_KEYS:
            if value:
                screens[key] = value
        elif key.startswith("controller."):
            aliases[key[len("controller."):].lower()] = value
    return screens, aliases


def read_device_config(game_dir: Path) -> tuple[dict[str, str], dict[str, str]]:
    path = game_dir / "config" / DEVICE_CONFIG_NAME
    if not path.is_file():
        return {}, {}
    return parse_device_config(read_text(path))


def render_device_config(assignments: dict[str, str], controllers: list[dict] | None = None) -> str:
    controllers = find_controllers() if controllers is None else controllers
    lines = [
        "# Explicit input device per split-screen viewport.",
        "# Values: keyboard, controller:<sdl-guid>, controller:name:<name>, or none.",
        "# Controller GUIDs are stable; aliases map them to SDL controller names.",
    ]
    for key in SCREEN_KEYS:
        value = assignments.get(key, "none")
        lines.append(f"{key}={value}")
    lines.append("")
    seen: dict[str, str] = {}
    for controller in controllers:
        guid = (controller.get("guid") or "").lower()
        if not guid or guid in seen:
            continue
        name = _display_name(controller)
        seen[guid] = name
        lines.append(f"controller.{guid}={name}")
    # Preserve controllerdb GUID aliases even when hardware is unplugged.
    if CONTROLLERDB.is_file():
        for line in read_text(CONTROLLERDB).splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            parts = stripped.split(",", 2)
            if len(parts) < 2:
                continue
            guid = parts[0].strip().lower()
            if not GUID_RE.fullmatch(guid) or guid in seen:
                continue
            name = parts[1].strip()
            seen[guid] = name
            lines.append(f"controller.{guid}={name}")
    return "\n".join(lines) + "\n"


def write_device_config(game_dir: Path, controllers: list[dict] | None = None) -> dict[str, str]:
    """Create or update the assignment file, preserving user screen choices."""
    controllers = find_controllers() if controllers is None else controllers
    config_dir = game_dir / "config"
    path = config_dir / DEVICE_CONFIG_NAME
    aliases: dict[str, str] = {}
    if path.is_file():
        screens, aliases = parse_device_config(read_text(path))
        defaults = default_assignments(controllers)
        for key in ("screen1", "screen2"):
            screens.setdefault(key, defaults[key])
    else:
        screens = default_assignments(controllers)
    merged_aliases: dict[str, str] = {}
    for controller in controllers:
        guid = (controller.get("guid") or "").lower()
        if guid:
            merged_aliases[guid] = _display_name(controller)
    # render_device_config already emits controllerdb aliases; pass current
    # controllers so connected devices use their live SDL display names.
    text = render_device_config(screens, controllers)
    # Preserve any custom alias overrides from an existing file for unplugged pads.
    if aliases:
        extra = []
        for guid, name in aliases.items():
            if guid not in merged_aliases and f"controller.{guid}=" not in text:
                extra.append(f"controller.{guid}={name}")
        if extra:
            text = text.rstrip("\n") + "\n" + "\n".join(extra) + "\n"
    config_dir.mkdir(parents=True, exist_ok=True)
    write_text(path, text)
    return screens


def assignment_errors(screens: dict[str, str], controllers: list[dict] | None = None) -> list[str]:
    errors: list[str] = []
    controllers = find_controllers() if controllers is None else controllers
    detected = {
        (controller.get("guid") or "").lower(): controller for controller in controllers if controller.get("guid")
    }
    seen_keyboard = False
    seen_controllers: set[str] = set()
    for key in SCREEN_KEYS:
        optional = key in ("screen3", "screen4")
        value = screens.get(key)
        if not value:
            if not optional:
                errors.append(f"{key} is not assigned")
            continue
        lower = value.strip().lower()
        if lower == "keyboard":
            if seen_keyboard:
                errors.append("keyboard cannot be assigned to more than one screen")
            seen_keyboard = True
        elif lower in ("none", "unassigned"):
            if not optional:
                errors.append(f"{key} is unassigned")
        elif lower.startswith("controller:"):
            ident = value.split(":", 1)[1].strip()
            if not ident:
                errors.append(f"{key} has an empty controller assignment")
            elif ident.lower().startswith("name:"):
                name = ident.split(":", 1)[1].strip()
                if not name:
                    errors.append(f"{key} has an empty controller name")
            elif GUID_RE.fullmatch(ident):
                guid = ident.lower()
                if guid in seen_controllers:
                    errors.append(f"controller {guid} is assigned to more than one screen")
                seen_controllers.add(guid)
                if detected and guid not in detected:
                    errors.append(f"{key} controller {guid} is not connected")
            else:
                errors.append(f"{key} controller must use a 32-hex SDL GUID or controller:name:<name>")
        else:
            errors.append(f"{key} has unknown device value {value!r}")
    return errors
