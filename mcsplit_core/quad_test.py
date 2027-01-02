"""Automated 4-player split-screen test using four virtual controllers at once."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .config import DEFAULT_DUO_BASE
from .device_config import DEVICE_CONFIG_NAME, render_device_config
from .duo import _client_pids, _stop_instance_clients, migrate_server_world, setup_duo
from .duo_test import _add_test_jvm_args, _log_text, _stop_processes, _wait_for
from .launch import find_prism_launcher
from .targets import prism_instance_dir
from .util import read_text, write_text
from .virtual_pad import (
    DRAGONRISE_VIRTUAL,
    PS3_VIRTUAL,
    PS4_PROFILE,
    XBOX_PROFILE,
    create_pad,
    profile_guid,
)


QUAD_PROFILES = (
    ("screen1", PS3_VIRTUAL),
    ("screen2", DRAGONRISE_VIRTUAL),
    ("screen3", XBOX_PROFILE),
    ("screen4", PS4_PROFILE),
)


def run_quad_input_test(base: str = DEFAULT_DUO_BASE) -> None:
    setup_duo(base, no_bootstrap=False)
    instance = prism_instance_dir(base)
    if instance is None:
        raise RuntimeError(f"Prism instance not found: {base}")
    if _client_pids(instance):
        raise RuntimeError(f"close the running Minecraft client for {base!r} first")
    game = instance / "minecraft"
    save_name = "Quad Test"
    migrate_server_world(base, dest_name=save_name, force=True)
    if not (game / "saves" / save_name).is_dir():
        raise RuntimeError(f"test save {save_name!r} could not be created")

    launcher = find_prism_launcher()
    if not launcher:
        raise RuntimeError("prismlauncher not found")

    device_path = game / "config" / DEVICE_CONFIG_NAME
    cfg_paths = [
        instance / "instance.cfg",
        game / "options.txt",
        game / "config" / "legacy4j.properties",
        game / "config" / "splitscreen-client.cfg",
        device_path,
    ]
    backups = {path: path.read_bytes() if path.is_file() else None for path in cfg_paths}
    log_path = game / "logs" / "latest.log"
    old_log_bytes = log_path.read_bytes() if log_path.is_file() else None
    old_log_stat = log_path.stat() if log_path.is_file() else None
    processes: list[subprocess.Popen] = []
    pads = []
    try:
        _add_test_jvm_args(instance / "instance.cfg", save_name="Quad_Test")
        assignments = {}
        controllers = []
        for screen, profile in QUAD_PROFILES:
            guid = profile_guid(profile)
            assignments[screen] = f"controller:{guid}"
            controllers.append(
                {
                    "guid": guid,
                    "name": profile["mapping_name"],
                    "sdl_name": profile["mapping_name"],
                }
            )
        write_text(device_path, render_device_config(assignments, controllers))

        options_path = game / "options.txt"
        options_text = read_text(options_path) if options_path.is_file() else ""
        if "pauseOnLostFocus:" in options_text:
            lines = [
                "pauseOnLostFocus:false" if line.startswith("pauseOnLostFocus:") else line
                for line in options_text.splitlines()
            ]
            write_text(options_path, "\n".join(lines) + "\n")
        else:
            write_text(options_path, options_text + "pauseOnLostFocus:false\n")

        pads = [create_pad(profile) for _screen, profile in QUAD_PROFILES]

        env = dict(os.environ)
        env.pop("SDL_GAMECONTROLLERCONFIG", None)
        env.pop("JAVA_TOOL_OPTIONS", None)
        started_at = time.time()
        process = subprocess.Popen(
            [*launcher, "--launch", base],
            cwd=game.parent.parent,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        processes.append(process)

        def fresh_log() -> bool:
            if not log_path.is_file():
                return False
            stat = log_path.stat()
            if old_log_stat is not None:
                if stat.st_ino == old_log_stat.st_ino and stat.st_size >= old_log_stat.st_size:
                    return False
            return stat.st_mtime >= started_at - 1.0

        def log_now() -> str:
            return _log_text(log_path, 0)

        def wait_for(predicate, timeout: float, description: str) -> None:
            try:
                _wait_for(predicate, timeout, description)
            except RuntimeError as exc:
                relevant = [
                    line
                    for line in log_now().splitlines()
                    if "tick pos=" not in line
                ]
                raise RuntimeError(
                    f"{exc}\nlog tail:\n" + "\n".join(relevant[-80:])
                ) from None

        wait_for(fresh_log, 20.0, "new latest.log")
        wait_for(
            lambda: "Starting integrated minecraft server" in log_now(),
            120.0,
            "test world to load",
        )
        wait_for(
            lambda: "Player 1 controller" in log_now() or "joined the game" in log_now(),
            30.0,
            "Player 1 controller/world",
        )
        wait_for(
            lambda: "[split-test] p=1 tick" in log_now(),
            30.0,
            "Player 1 controller context",
        )

        def state(player: int):
            matches = re.findall(
                rf"\[split-test\] p={player} tick pos=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
                rf"yaw=([-0-9.]+) pitch=([-0-9.]+) move=\(([-0-9.]+),([-0-9.]+)\)",
                log_now(),
            )
            if not matches:
                raise RuntimeError(f"no movement state logged for player {player}")
            return tuple(float(v) for v in matches[-1])

        def last_screen(player: int):
            matches = re.findall(rf"\[split-test\] p={player} screen=(\S+)", log_now())
            return matches[-1] if matches else None

        def hdist(a, b) -> float:
            return ((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5

        def lateral_delta(before, after) -> float:
            # Positive = moved left relative to the player's facing yaw.
            yaw = math.radians(before[3])
            dx = after[0] - before[0]
            dz = after[2] - before[2]
            return dx * math.cos(yaw) + dz * math.sin(yaw)

        time.sleep(1.5)

        for index in range(1, len(pads)):
            screen, profile = QUAD_PROFILES[index]
            player = index + 1
            print(f"pressing START on virtual {profile['name']} for Player {player}")
            pads[index].tap(profile["start_button"], 0.45)
            wait_for(
                lambda player=player: re.search(
                    rf"\[split-test\] p={player} screen=null", log_now()
                )
                is not None,
                30.0,
                f"Player {player} to join after START",
            )
            time.sleep(0.5)

        all_log = log_now()
        for player in range(1, len(pads) + 1):
            if f"[split-test] p={player} tick" not in all_log:
                raise RuntimeError(f"Player {player} controller context did not start")
            if last_screen(player) != "null":
                raise RuntimeError(
                    f"Player {player} opened a screen while joining: {last_screen(player)}"
                )
        print("all 4 players joined with their assigned controllers")

        time.sleep(1.0)

        print("checking all four controllers moving/strafing at the same time")
        before = [state(player) for player in range(1, 5)]
        # Alternate left/right so cross-talk would show up in moveStrafe signs.
        for index, pad in enumerate(pads):
            pad.axis(0, -30000 if index % 2 == 0 else 30000)
            pad.syn()
        time.sleep(1.2)
        held = [state(player) for player in range(1, 5)]
        for pad in pads:
            pad.axis(0, 0)
            pad.syn()
        time.sleep(0.5)
        after = [state(player) for player in range(1, 5)]
        time.sleep(0.8)
        settled = [state(player) for player in range(1, 5)]
        for index in range(4):
            player = index + 1
            direction = +1 if index % 2 == 0 else -1
            if direction > 0 and held[index][6] < 0.5:
                raise RuntimeError(
                    f"Player {player} left input not registered (moveStrafe={held[index][6]})"
                )
            if direction < 0 and held[index][6] > -0.5:
                raise RuntimeError(
                    f"Player {player} right input not registered (moveStrafe={held[index][6]})"
                )
            lateral = lateral_delta(before[index], held[index])
            if direction > 0 and lateral < 0.08:
                raise RuntimeError(
                    f"Player {player} did not move left (lateral={lateral:.3f})"
                )
            if direction < 0 and lateral > -0.08:
                raise RuntimeError(
                    f"Player {player} did not move right (lateral={lateral:.3f})"
                )
            if abs(after[index][5]) > 0.1 or abs(after[index][6]) > 0.1:
                raise RuntimeError(
                    f"Player {player} movement stuck after release (move={after[index][5:]})"
                )
            if abs(settled[index][5]) > 0.1 or abs(settled[index][6]) > 0.1:
                raise RuntimeError(
                    f"Player {player} movement stuck after settling (move={settled[index][5:]})"
                )
            if hdist(settled[index], after[index]) > 0.2:
                raise RuntimeError(f"Player {player} kept walking after stick release")

        print("checking all four right sticks looking at the same time")
        look_before = [state(player) for player in range(1, 5)]
        for pad in pads:
            pad.axis(3, 30000)
            pad.syn()
        time.sleep(0.9)
        for pad in pads:
            pad.axis(3, 0)
            pad.syn()
        time.sleep(0.5)
        look_after = [state(player) for player in range(1, 5)]
        for index in range(4):
            player = index + 1
            delta = abs(look_after[index][3] - look_before[index][3])
            if delta < 3.0:
                raise RuntimeError(
                    f"Player {player} camera did not turn (yaw delta={delta:.2f})"
                )

        print("checking per-player Y inventory isolation")
        for index, pad in enumerate(pads):
            player = index + 1
            profile = QUAD_PROFILES[index][1]
            pad.tap(profile["y_button"], 0.35)
            _wait_for(
                lambda player=player: last_screen(player) not in (None, "null"),
                8.0,
                f"Player {player} inventory to open",
            )
            for other in range(1, 5):
                if other != player and last_screen(other) not in (None, "null"):
                    raise RuntimeError(
                        f"Player {other} screen opened from Player {player} Y input"
                    )
            pad.tap(profile["start_button"], 0.35)
            _wait_for(
                lambda player=player: last_screen(player) == "null",
                8.0,
                f"Player {player} inventory to close",
            )
            time.sleep(0.3)

        print("checking all four Y inventories opening and closing at the same time")
        for index, pad in enumerate(pads):
            pad.button(QUAD_PROFILES[index][1]["y_button"], True)
            pad.syn()
        time.sleep(0.35)
        for index, pad in enumerate(pads):
            pad.button(QUAD_PROFILES[index][1]["y_button"], False)
            pad.syn()
        _wait_for(
            lambda: all(last_screen(player) not in (None, "null") for player in range(1, 5)),
            10.0,
            "all four inventories to open",
        )
        for index, pad in enumerate(pads):
            pad.button(QUAD_PROFILES[index][1]["start_button"], True)
            pad.syn()
        time.sleep(0.35)
        for index, pad in enumerate(pads):
            pad.button(QUAD_PROFILES[index][1]["start_button"], False)
            pad.syn()
        _wait_for(
            lambda: all(last_screen(player) == "null" for player in range(1, 5)),
            10.0,
            "all four inventories to close",
        )

        print(
            "PASS 4-controller split-screen join, simultaneous input, and per-player isolation"
        )
    finally:
        if processes:
            _stop_processes(processes)
        _stop_instance_clients(instance)
        for pad in pads:
            pad.close()
        for path, backup in backups.items():
            if backup is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(backup)
        if old_log_bytes is None:
            log_path.unlink(missing_ok=True)
        else:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_bytes(old_log_bytes)
        shutil.rmtree(game / "saves" / save_name, ignore_errors=True)
