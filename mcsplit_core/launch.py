"""Launch PrismLauncher or TLauncher with SDL mappings in the environment."""

from __future__ import annotations

import os
import shutil
import subprocess

from .config import DEFAULT_PRISM_NAME, PRISM_FLATPAK_ID, sdl_config
from .targets import Target, find_tlauncher_command, prism_instance_dir


def find_prism_launcher() -> list[str] | None:
    for name in ("prismlauncher", "PrismLauncher", "prism-launcher"):
        found = shutil.which(name)
        if found:
            return [found]
    flatpak = shutil.which("flatpak")
    if flatpak:
        try:
            result = subprocess.run(
                [flatpak, "info", PRISM_FLATPAK_ID],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            result = None
        if result is not None and result.returncode == 0:
            return [flatpak, "run", PRISM_FLATPAK_ID]
    return None


def build_launch_env(target: Target, base: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(os.environ if base is None else base)
    if not target.jinput:
        mapping = sdl_config()
        if mapping:
            env["SDL_GAMECONTROLLERCONFIG"] = mapping
    else:
        env.pop("SDL_GAMECONTROLLERCONFIG", None)
    return env


def launch_target(target: Target, launcher_cmd: str | None = None) -> None:
    env = build_launch_env(target)
    if target.kind == "prism":
        name = target.name or DEFAULT_PRISM_NAME
        instance = prism_instance_dir(name)
        if instance is None:
            raise RuntimeError(f"Prism instance not found: {name}")
        launcher = find_prism_launcher()
        if not launcher:
            raise RuntimeError(
                "prismlauncher not found in PATH and Flatpak PrismLauncher is not installed"
            )
        command = [*launcher, "--launch", name]
        os.execvpe(command[0], command, env)
        return
    if target.kind == "tlauncher":
        if not target.game_dir().is_dir():
            raise RuntimeError(f"TLauncher game directory not found: {target.game_dir()}")
        command = find_tlauncher_command(launcher_cmd or target.launcher_cmd, target.game_dir())
        if not command:
            raise RuntimeError(
                "TLauncher executable not found; pass --launcher-cmd \"...\" or start "
                "TLauncher from a terminal launched by ./mcsplit.py"
            )
        print(f"launching TLauncher: {' '.join(command)}")
        os.execvpe(command[0], command, env)
        return
    raise RuntimeError(
        "generic game directories cannot be auto-launched; start your launcher with "
        "SDL_GAMECONTROLLERCONFIG set from controllerdb.txt"
    )
