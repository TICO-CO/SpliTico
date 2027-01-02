"""Install targets, target memory and TLauncher discovery."""

from __future__ import annotations

import os
import shlex
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

from .config import (
    DEFAULT_PRISM_NAME,
    MARKER,
    STATE_FILE,
    default_tlauncher_dir,
    prism_data_dirs,
    prism_dir,
    tlauncher_dirs,
)
from .install import has_forge_1122, java8_path
from .util import read_json, read_text, write_json


@dataclass
class Target:
    """Install target remembered in work/target.json."""

    kind: str  # prism | tlauncher | dir
    name: str | None = None
    path: str | None = None
    launcher_cmd: str | None = None
    jinput: bool = False

    def game_dir(self) -> Path:
        if self.kind == "prism":
            instance = prism_instance_dir(self.name or DEFAULT_PRISM_NAME)
            if instance is None:
                instance = prism_dir() / "instances" / (self.name or DEFAULT_PRISM_NAME)
            return instance / "minecraft"
        if not self.path:
            raise RuntimeError("saved target has no game directory")
        return Path(self.path).expanduser()

    def label(self) -> str:
        if self.kind == "prism":
            return f"Prism instance {self.name!r}"
        if self.kind == "tlauncher":
            return f"TLauncher ({self.path})"
        return f"game directory ({self.path})"

    def to_dict(self) -> dict:
        data = asdict(self)
        return {key: value for key, value in data.items() if value not in (None, False) or key == "kind"}

    @classmethod
    def from_dict(cls, data: object) -> Target | None:
        if not isinstance(data, dict):
            return None
        kind = data.get("kind")
        if kind not in {"prism", "tlauncher", "dir"}:
            return None
        return cls(
            kind=str(kind),
            name=str(data["name"]) if data.get("name") else None,
            path=str(data["path"]) if data.get("path") else None,
            launcher_cmd=str(data["launcher_cmd"]) if data.get("launcher_cmd") else None,
            jinput=bool(data.get("jinput", False)),
        )


def prism_instance_dir(name: str) -> Path | None:
    for base in prism_data_dirs():
        instance = base / "instances" / name
        if instance.is_dir():
            return instance
    return None


def load_saved_target(state_path: Path | None = None) -> Target | None:
    path = STATE_FILE if state_path is None else state_path
    return Target.from_dict(read_json(path))


def save_target(target: Target, state_path: Path | None = None) -> None:
    path = STATE_FILE if state_path is None else state_path
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, target.to_dict())


def _marker_kind(game_dir: Path) -> str:
    marker = game_dir / MARKER
    if not marker.is_file():
        return ""
    text = read_text(marker)
    for line in text.splitlines():
        if line.startswith("kind="):
            return line.partition("=")[2].strip()
    return ""


def detect_existing_target() -> Target | None:
    """Find a target previously managed by mcsplit (Prism first, then TLauncher)."""
    managed: list[Target] = []
    for base in prism_data_dirs():
        instances = base / "instances"
        if not instances.is_dir():
            continue
        if (instances / DEFAULT_PRISM_NAME / MARKER).is_file():
            return Target("prism", name=DEFAULT_PRISM_NAME)
        for entry in sorted(instances.iterdir()):
            if (entry / MARKER).is_file():
                managed.append(Target("prism", name=entry.name))
    if managed:
        return managed[0]
    for game_dir in tlauncher_dirs():
        if game_dir.is_dir() and _marker_kind(game_dir) == "tlauncher":
            return Target("tlauncher", path=str(game_dir.resolve()))
    return None


def detect_install_target() -> Target | None:
    """Auto-pick a target when setting up for the first time."""
    existing = detect_existing_target()
    if existing is not None:
        return existing
    for base in prism_data_dirs():
        if (base / "instances").is_dir():
            return Target("prism", name=DEFAULT_PRISM_NAME)
    for game_dir in tlauncher_dirs():
        if game_dir.is_dir():
            return Target("tlauncher", path=str(game_dir.resolve()))
    return None


def resolve_target(
    prism_spec: str | None = None,
    tlauncher_spec: str | None = None,
    dir_spec: str | None = None,
    mode: str = "existing",
) -> Target | None:
    """Resolve an explicit flag, the saved target, or a sensible auto-detection."""
    if prism_spec is not None:
        return Target("prism", name=prism_spec or DEFAULT_PRISM_NAME)
    if tlauncher_spec is not None:
        path = Path(tlauncher_spec).expanduser() if tlauncher_spec else default_tlauncher_dir()
        return Target("tlauncher", path=str(path.resolve()))
    if dir_spec:
        return Target("dir", path=str(Path(dir_spec).expanduser().resolve()))
    saved = load_saved_target()
    if saved is not None:
        return saved
    existing = detect_existing_target()
    if existing is not None:
        return existing
    return detect_install_target() if mode == "install" else None


def resolve_install_target(
    prism_spec: str | None = None,
    tlauncher_spec: str | None = None,
    dir_spec: str | None = None,
) -> Target:
    target = resolve_target(prism_spec, tlauncher_spec, dir_spec, mode="install")
    if target is None:
        from .launch import detect_launcher

        if detect_launcher() is None:
            raise RuntimeError(
                "no supported Minecraft launcher found: install PrismLauncher or TLauncher"
            )
        raise RuntimeError(
            "no PrismLauncher or TLauncher target found; use "
            "--prism [NAME], --tlauncher [GAME_DIR] or --dir GAME_DIR"
        )
    return target


def _desktop_exec(path: Path) -> list[str] | None:
    in_entry = False
    exec_line = ""
    for raw in read_text(path).splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            in_entry = line == "[Desktop Entry]"
            continue
        if in_entry and line.startswith("Exec="):
            exec_line = line.partition("=")[2].strip()
            break
    if not exec_line:
        return None
    tokens = shlex.split(exec_line)
    ignored = {"%u", "%U", "%f", "%F", "%i", "%c", "%k"}
    tokens = [token for token in tokens if token not in ignored]
    return tokens or None


def find_tlauncher_command(
    launcher_cmd: str | None = None, game_dir: Path | None = None
) -> list[str] | None:
    """Locate TLauncher via override, TLAUNCHER_CMD, PATH, jars or .desktop files."""
    explicit = launcher_cmd or os.environ.get("TLAUNCHER_CMD")
    if explicit:
        return shlex.split(explicit)
    for name in ("tlauncher", "TLauncher", "tlauncher.sh"):
        found = shutil.which(name)
        if found:
            return [found]
    home = Path.home()
    jars = [
        home / "TLauncher.jar",
        home / "tlauncher.jar",
        home / ".tlauncher" / "TLauncher.jar",
        home / "TLauncher" / "TLauncher.jar",
    ]
    for jar in jars:
        if jar.is_file():
            java = java8_path(game_dir) or shutil.which("java") or "java"
            return [str(java), "-jar", str(jar)]
    xdg_apps = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "applications"
    app_dirs = [
        xdg_apps,
        home / ".local" / "share" / "applications",
        Path("/usr/local/share/applications"),
        Path("/usr/share/applications"),
    ]
    seen: set[Path] = set()
    for directory in app_dirs:
        if directory in seen or not directory.is_dir():
            continue
        seen.add(directory)
        for desktop in sorted(directory.glob("*.desktop")):
            if "tlauncher" not in desktop.name.lower():
                continue
            command = _desktop_exec(desktop)
            if command:
                return command
    return None


def has_existing_forge(target: Target) -> bool:
    game = target.game_dir()
    return game.is_dir() and has_forge_1122(game)
