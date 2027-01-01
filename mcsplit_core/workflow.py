"""High-level install and setup workflows."""

from __future__ import annotations

from .config import DEFAULT_PRISM_NAME
from .doctor import doctor
from .install import install_dir, install_prism, install_tlauncher
from .launch import launch_target
from .targets import Target, prism_instance_dir, save_target
from .util import bootstrap


def install_target(
    target: Target,
    force: bool = False,
    use_jinput: bool = False,
    no_bootstrap: bool = False,
) -> Target:
    if not no_bootstrap:
        bootstrap()
    target.jinput = bool(use_jinput)
    if target.kind == "prism":
        name = target.name or DEFAULT_PRISM_NAME
        existing = prism_instance_dir(name)
        data_dir = existing.parent.parent if existing is not None else None
        install_prism(name, force, use_jinput=use_jinput, data_dir=data_dir)
    elif target.kind == "tlauncher":
        install_tlauncher(target.game_dir(), use_jinput=use_jinput)
    else:
        install_dir(target.game_dir(), use_jinput=use_jinput)
    save_target(target)
    return target


def setup_target(
    target: Target,
    force: bool = False,
    use_jinput: bool = False,
    no_bootstrap: bool = False,
    do_launch: bool = False,
    launcher_cmd: str | None = None,
) -> int:
    if launcher_cmd:
        target.launcher_cmd = launcher_cmd
    install_target(target, force=force, use_jinput=use_jinput, no_bootstrap=no_bootstrap)
    print(f"saved target: {target.label()}")
    problems = doctor(target)
    if problems:
        print("fix the problems above, then rerun ./mcsplit.py setup --no-bootstrap")
        return 1
    if do_launch:
        launch_target(target, launcher_cmd)
        return 0
    print("next: ./mcsplit.py launch")
    return 0
