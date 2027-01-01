"""Two separate Prism instances, one bound to each physical controller."""

from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path

from .config import (
    DEFAULT_DUO_BASE,
    DUO_CONTROLLER_NAMES,
    DUO_EXCLUDED_MODS,
    DUO_OFFLINE_NAMES,
    DUO_P2_SUFFIX,
    PACK,
    sdl_mappings,
)
from .controllers import find_controllers
from .duo_server import install_server, start_server
from .layout import (
    choose_output,
    i3_available,
    i3_outputs,
    minecraft_window_ids,
    place_window,
    set_bar_mode,
    wait_for_new_windows,
)
from .install import install_duo_prism, java8_path
from .launch import find_prism_launcher
from .targets import prism_instance_dir
from .util import bootstrap, read_text


def duo_instance_names(base: str = DEFAULT_DUO_BASE) -> tuple[str, str]:
    return base, f"{base}{DUO_P2_SUFFIX}"


def duo_launch_commands(
    launcher: list[str],
    base: str = DEFAULT_DUO_BASE,
    offline_names: tuple[str, str] | None = DUO_OFFLINE_NAMES,
) -> list[list[str]]:
    names = duo_instance_names(base)
    commands: list[list[str]] = []
    for index, name in enumerate(names):
        command = [*launcher, "--launch", name, "--server", "127.0.0.1"]
        if offline_names is not None:
            command += ["--offline", offline_names[index]]
        commands.append(command)
    return commands


def setup_duo(
    base: str = DEFAULT_DUO_BASE,
    force: bool = False,
    no_bootstrap: bool = False,
    controller_names: tuple[str, str] = DUO_CONTROLLER_NAMES,
) -> None:
    if not no_bootstrap:
        bootstrap()
    names = duo_instance_names(base)
    for index, name in enumerate(names):
        existing = prism_instance_dir(name)
        data_dir = existing.parent.parent if existing is not None else None
        install_duo_prism(
            name, index, controller_name=controller_names[index], force=force, data_dir=data_dir
        )
    install_server()
    print()
    print(
        f"duo instances ready: {names[0]!r} (controller {controller_names[0]!r}) "
        f"and {names[1]!r} (controller {controller_names[1]!r})"
    )
    print("next: ./mcsplit.py duo launch (starts the shared server and joins both clients)")
    print("stop the server later with: ./mcsplit.py duo stop")


def launch_duo(
    base: str = DEFAULT_DUO_BASE,
    offline_names: tuple[str, str] | None = DUO_OFFLINE_NAMES,
    output_name: str | None = None,
) -> None:
    names = duo_instance_names(base)
    for name in names:
        if prism_instance_dir(name) is None:
            raise RuntimeError(f"Prism duo instance not found: {name} (run ./mcsplit.py duo setup)")
    launcher = find_prism_launcher()
    if not launcher:
        raise RuntimeError(
            "prismlauncher not found in PATH and Flatpak PrismLauncher is not installed"
        )
    start_server()
    commands = duo_launch_commands(launcher, base, offline_names)
    mode = "offline " + "/".join(offline_names) if offline_names else "active Prism account"
    print(f"launching two instances into 127.0.0.1 ({mode}):")
    for command in commands:
        print("  " + " ".join(command))
    use_i3 = i3_available()
    outputs = i3_outputs() if use_i3 else []
    target_output = choose_output(outputs, output_name) if use_i3 else None
    if use_i3 and target_output is None:
        raise RuntimeError(f"i3 output not found: {output_name or 'primary'}")
    known_windows = minecraft_window_ids() if use_i3 else set()
    processes: list[subprocess.Popen] = []
    try:
        if use_i3:
            set_bar_mode("invisible")
        for index, (name, command) in enumerate(zip(names, commands)):
            known_before = minecraft_window_ids() if use_i3 else set()
            processes.append(subprocess.Popen(command, start_new_session=True))
            if use_i3:
                windows = wait_for_new_windows(known_before, 1)
                if not windows:
                    raise RuntimeError(f"did not find Minecraft window for {name!r}")
                time.sleep(3.0)
                if place_window(windows[0], index, outputs, output_name):
                    rect = target_output["rect"]
                    print(
                        f"placed {name!r} borderless on {target_output.get('name')} "
                        f"{'top' if index == 0 else 'bottom'} half ({rect['width']}x{rect['height'] // 2})"
                    )
                else:
                    print(f"warn: could not place i3 window for {name!r}")
            else:
                time.sleep(4.0)
        for process in processes:
            process.wait()
    except KeyboardInterrupt:
        pass


def _check_duo_instance(name: str, controller_index: int) -> int:
    print(f"== Duo instance {name!r}")
    instance = prism_instance_dir(name)
    if instance is None:
        print(f"ERROR   Prism instance not found: {name}")
        return 1
    problems = 0
    game = instance / "minecraft"
    mods_dir = game / "mods"
    for mod in PACK["mods"]:
        path = mods_dir / mod["file"]
        if mod["name"] in DUO_EXCLUDED_MODS:
            if path.exists():
                print(f"ERROR   {mod['name']} must not be installed in duo mode ({path.name})")
                problems += 1
        elif path.is_file():
            print(f"ok      {mod['name']} {mod['version']}")
        else:
            print(f"missing {mod['name']} ({mod['file']})")
            problems += 1
    props_path = game / "config" / "legacy4j.properties"
    props = read_text(props_path) if props_path.is_file() else ""
    if re.search(r"^controllerSupport=true$", props, re.M):
        print("ok      Legacy4J controllerSupport=true")
    else:
        print("ERROR   controllerSupport=true missing in config/legacy4j.properties")
        problems += 1
    if re.search(rf"^selectedController={controller_index}$", props, re.M):
        print(f"ok      selectedController={controller_index}")
    else:
        print(f"ERROR   selectedController={controller_index} missing in config/legacy4j.properties")
        problems += 1
    expected_controller = DUO_CONTROLLER_NAMES[controller_index]
    m = re.search(r"^selectedControllerName=(.*)$", props, re.M)
    if m and expected_controller.lower() in m.group(1).strip().lower():
        print(f"ok      selectedControllerName={m.group(1).strip()}")
    else:
        print(
            f"ERROR   selectedControllerName should match {expected_controller!r} "
            "in config/legacy4j.properties"
        )
        problems += 1
    cfg = instance / "instance.cfg"
    cfg_text = read_text(cfg) if cfg.is_file() else ""
    if "-Dlegacy.backgroundControllerInput=true" in cfg_text:
        print("ok      background controller input enabled")
    else:
        print("ERROR   -Dlegacy.backgroundControllerInput=true missing from instance.cfg")
        problems += 1
    return problems


def doctor_duo(base: str = DEFAULT_DUO_BASE) -> int:
    names = duo_instance_names(base)
    print("== Controllers")
    controllers = find_controllers()
    for controller in controllers:
        print(f"found   {controller['name']} guid={controller['guid'] or '?'}")
    if len(controllers) < 2:
        print(f"warn    {len(controllers)} controller(s) detected; duo mode expects two")
    print(f"ok      {len(sdl_mappings())} mapping(s) in controllerdb.txt")
    if java8_path() is None:
        print("ERROR   Java 8 not found (set JAVA8_HOME)")
        problems = 1
    else:
        problems = 0
    for index, name in enumerate(names):
        problems += _check_duo_instance(name, index)
    print("== Result")
    print("ok" if problems == 0 else f"{problems} problem(s)")
    return problems
