"""Automated split-screen join/isolation test using virtual controllers."""

from __future__ import annotations

import math
import os
import re
import signal
import shutil
import subprocess
import time
from pathlib import Path

from .config import DEFAULT_DUO_BASE
from .device_config import DEVICE_CONFIG_NAME, render_device_config
from .duo import _client_pids, _stop_instance_clients, migrate_server_world, setup_duo
from .launch import find_prism_launcher
from .targets import prism_instance_dir
from .util import read_text, write_text
from .virtual_pad import VirtualKeyboard, VirtualPad, KEY_D, KEY_E, KEY_ESC, KEY_W, KEY_A


PS3_VIRTUAL = {
    "name": "PS3 Virtual",
    "bus": 0x0003,
    "vendor": 0x054C,
    "product": 0x0268,
    "version": 0x8111,
    "mapping_name": "PS3 Controller",
    # PS3 mapping start:b9, y:b2.
    "start_button": 0x130 + 9,
    "y_button": 0x132,
}

DRAGONRISE_VIRTUAL = {
    "name": "DragonRise Virtual",
    "bus": 0x0003,
    "vendor": 0x0079,
    "product": 0x0006,
    "version": 0x0110,
    "mapping_name": "DragonRise Inc. Generic USB Joystick",
    # DragonRise mapping start:b9, y:b0.
    "start_button": 0x130 + 9,
    "y_button": 0x130,
}


def _wait_for(predicate, timeout: float, description: str) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.5)
    raise RuntimeError(f"timed out waiting for {description}")


def _log_text(path: Path, offset: int) -> str:
    if not path.is_file():
        return ""
    with path.open("rb") as handle:
        handle.seek(offset)
        return handle.read().decode("utf-8", errors="replace")


def _stop_processes(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except OSError:
            pass
    for process in processes:
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass


def _add_test_jvm_args(cfg_path: Path) -> None:
    text = read_text(cfg_path)
    extra = [
        "-Dmcsplit.testSave=Duo_Test",
        "-Dmcsplit.testLog=true",
        "-Dmcsplit.testPreferLastPs3=true",
        "-Dmcsplit.testKeyboard=true",
        "-Dmcsplit.testMouse=true",
    ]
    lines = text.splitlines()
    found = False
    for index, line in enumerate(lines):
        if line.startswith("JvmArgs="):
            value = line[len("JvmArgs="):].strip()
            quoted = value.startswith('"') and value.endswith('"')
            if quoted:
                value = value[1:-1]
            for arg in extra:
                if arg not in value.split():
                    value = (value + " " + arg).strip()
            lines[index] = f"JvmArgs={value}"
            found = True
            break
    if not found:
        lines.append("JvmArgs=" + " ".join(["-Dsplitscreen.sdl=on", *extra]))
    write_text(cfg_path, "\n".join(lines) + "\n")


def _pad(profile: dict) -> VirtualPad:
    return VirtualPad(
        profile["name"],
        profile["bus"],
        profile["vendor"],
        profile["product"],
        profile["version"],
    )


def _focus_window(title_part: str) -> None:
    """Activate the game window so virtual keyboard events reach it."""
    import ctypes

    out = subprocess.run(
        ["xprop", "-root", "_NET_CLIENT_LIST"], capture_output=True, text=True, check=False
    ).stdout
    ids = re.findall(r"0x[0-9a-fA-F]+", out)
    target = None
    for wid in ids:
        info = subprocess.run(
            ["xprop", "-id", wid, "WM_NAME"], capture_output=True, text=True, check=False
        ).stdout
        if title_part.lower() in info.lower():
            target = int(wid, 16)
            break
    if target is None:
        return
    try:
        lib = ctypes.CDLL("libX11.so.6")
        lib.XOpenDisplay.restype = ctypes.c_void_p
        display = lib.XOpenDisplay(None)
        if not display:
            return
        lib.XRaiseWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        lib.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        lib.XFlush.argtypes = [ctypes.c_void_p]
        lib.XRaiseWindow(display, target)
        lib.XSetInputFocus(display, target, 2, 0)
        lib.XFlush(display)
    except OSError:
        pass


def run_duo_input_test(base: str = DEFAULT_DUO_BASE) -> None:
    setup_duo(base, no_bootstrap=False)
    instance = prism_instance_dir(base)
    if instance is None:
        raise RuntimeError(f"Prism instance not found: {base}")
    if _client_pids(instance):
        raise RuntimeError(f"close the running Minecraft client for {base!r} first")
    game = instance / "minecraft"
    migrate_server_world(base, dest_name="Duo Test", force=True)
    if not (game / "saves" / "Duo Test").is_dir():
        raise RuntimeError("test save 'Duo Test' could not be created")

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
    old_log_stat = log_path.stat() if log_path.is_file() else None
    processes: list[subprocess.Popen] = []
    pads: list[VirtualPad] = []
    keyboards: list[VirtualKeyboard] = []
    try:
        _add_test_jvm_args(instance / "instance.cfg")
        write_text(
            device_path,
            render_device_config(
                {
                    "screen1": "controller:030000004c0500006802000011810000",
                    "screen2": "controller:03000000790000000600000010010000",
                },
                [
                    {
                        "guid": "030000004c0500006802000011810000",
                        "name": "Sony PLAYSTATION(R)3 Controller",
                        "sdl_name": "PS3 Controller",
                    },
                    {
                        "guid": "03000000790000000600000010010000",
                        "name": "DragonRise Inc. Generic USB Joystick",
                        "sdl_name": "DragonRise Inc. Generic USB Joystick",
                    },
                ],
            ),
        )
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
        pad1 = _pad(PS3_VIRTUAL)
        pads.append(pad1)
        pad2 = _pad(DRAGONRISE_VIRTUAL)
        pads.append(pad2)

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

        _wait_for(fresh_log, 20.0, "new latest.log")
        _wait_for(
            lambda: "Starting integrated minecraft server" in _log_text(log_path, 0),
            120.0,
            "test world to load",
        )
        _wait_for(
            lambda: "Player 1 controller" in _log_text(log_path, 0)
            or "joined the game" in _log_text(log_path, 0),
            30.0,
            "Player 1 controller/world",
        )
        _wait_for(
            lambda: "[split-test] p=1 tick" in _log_text(log_path, 0),
            30.0,
            "Player 1 controller context",
        )

        def state(player: int):
            matches = re.findall(
                rf"\[split-test\] p={player} tick pos=\(([-0-9.]+),([-0-9.]+),([-0-9.]+)\) "
                rf"yaw=([-0-9.]+) pitch=([-0-9.]+) move=\(([-0-9.]+),([-0-9.]+)\)",
                _log_text(log_path, 0),
            )
            if not matches:
                raise RuntimeError(f"no movement state logged for player {player}")
            return tuple(float(v) for v in matches[-1])

        def last_screen(player: int):
            matches = re.findall(rf"\[split-test\] p={player} screen=(\S+)", _log_text(log_path, 0))
            return matches[-1] if matches else None

        def hdist(a, b) -> float:
            return ((a[0] - b[0]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5

        def lateral_delta(before, after) -> float:
            # Positive = moved left relative to the player's facing yaw.
            yaw = math.radians(before[3])
            dx = after[0] - before[0]
            dz = after[2] - before[2]
            return dx * math.cos(yaw) + dz * math.sin(yaw)

        def check_strafe(label, before, held, after, direction: int, tol: float = 0.08) -> None:
            # Minecraft moveStrafe: left = +1, right = -1.
            if direction > 0 and held[6] < 0.5:
                raise RuntimeError(
                    f"{label}: left input not registered (moveStrafe={held[6]})"
                )
            if direction < 0 and held[6] > -0.5:
                raise RuntimeError(
                    f"{label}: right input not registered (moveStrafe={held[6]})"
                )
            lateral = lateral_delta(before, held)
            if direction > 0 and lateral < tol:
                raise RuntimeError(
                    f"{label}: expected left movement, got lateral={lateral:.3f} "
                    f"(dx={held[0]-before[0]:.3f}, dz={held[2]-before[2]:.3f})"
                )
            if direction < 0 and lateral > -tol:
                raise RuntimeError(
                    f"{label}: expected right movement, got lateral={lateral:.3f} "
                    f"(dx={held[0]-before[0]:.3f}, dz={held[2]-before[2]:.3f})"
                )
            if abs(after[5]) > 0.1 or abs(after[6]) > 0.1:
                raise RuntimeError(
                    f"{label}: movement stuck after release (move={after[5:]})"
                )

        def assert_no_input(label, player: int) -> None:
            current = state(player)
            if abs(current[5]) > 0.1 or abs(current[6]) > 0.1:
                raise RuntimeError(
                    f"{label}: player {player} received movement input {current[5:]}"
                )

        time.sleep(1.5)
        p1_initial = state(1)
        print("testing virtual PS3 controller as Player 1")
        pad1.axis(1, -30000)
        pad1.syn()
        time.sleep(1.2)
        p1_held = state(1)
        pad1.axis(1, 0)
        pad1.syn()
        time.sleep(0.5)
        p1_moved = state(1)
        p1_dist = sum((p1_moved[i] - p1_initial[i]) ** 2 for i in range(3)) ** 0.5
        p1_move = max(abs(p1_held[5]), abs(p1_held[6]))
        if p1_move < 0.5 and p1_dist < 0.3:
            raise RuntimeError(
                f"Player 1 did not move with PS3 left stick (dist={p1_dist:.3f}, move={p1_held[5:]})"
            )
        p1_yaw0 = p1_moved[3]
        pad1.axis(3, 30000)
        pad1.syn()
        time.sleep(0.8)
        pad1.axis(3, 0)
        pad1.syn()
        time.sleep(0.4)
        p1_turned = state(1)
        if abs(p1_turned[3] - p1_yaw0) < 3.0:
            raise RuntimeError(
                f"Player 1 camera did not turn (delta={abs(p1_turned[3] - p1_yaw0):.2f})"
            )
        print("pressing Y on virtual Player 1")
        pad1.tap(PS3_VIRTUAL["y_button"], 0.35)
        _wait_for(lambda: last_screen(1) not in (None, "null"), 8.0, "Player 1 inventory to open")
        if last_screen(2) not in (None, "null"):
            raise RuntimeError("Player 2 screen opened from Player 1 Y input")
        pad1.tap(PS3_VIRTUAL["start_button"], 0.35)
        _wait_for(lambda: last_screen(1) == "null", 8.0, "Player 1 inventory to close")
        time.sleep(0.5)

        print("checking Player 1 solo left/right before Player 2 joins")
        p1_solo_l0 = state(1)
        pad1.axis(0, -30000)
        pad1.syn()
        time.sleep(1.0)
        p1_solo_l = state(1)
        pad1.axis(0, 0)
        pad1.syn()
        time.sleep(0.7)
        p1_solo_l_after = state(1)
        check_strafe("Player 1 solo left", p1_solo_l0, p1_solo_l, p1_solo_l_after, +1)
        p1_solo_r0 = state(1)
        pad1.axis(0, 30000)
        pad1.syn()
        time.sleep(1.0)
        p1_solo_r = state(1)
        pad1.axis(0, 0)
        pad1.syn()
        time.sleep(0.7)
        p1_solo_r_after = state(1)
        check_strafe("Player 1 solo right", p1_solo_r0, p1_solo_r, p1_solo_r_after, -1)

        print("pressing START on virtual DragonRise controller")
        pad2.tap(DRAGONRISE_VIRTUAL["start_button"], 0.45)
        _wait_for(
            lambda: "Player 2 joining" in _log_text(log_path, 0)
            or "p=2 screen=null" in _log_text(log_path, 0),
            30.0,
            "Player 2 to join after START",
        )
        _wait_for(
            lambda: "[split-test] p=2 screen=null" in _log_text(log_path, 0),
            15.0,
            "Player 2 controller context",
        )
        time.sleep(1.5)
        p1_screens_before = list(
            re.findall(r"\[split-test\] p=1 screen=(\S+)", _log_text(log_path, 0))
        )
        print("pressing Y on virtual Player 2")
        pad2.tap(DRAGONRISE_VIRTUAL["y_button"], 0.4)
        _wait_for(
            lambda: last_screen(2) not in (None, "null"),
            10.0,
            "Player 2 inventory to open",
        )
        if last_screen(1) != "null":
            raise RuntimeError("Player 1 screen opened from Player 2 Y input")
        p1_screens_after = re.findall(r"\[split-test\] p=1 screen=(\S+)", _log_text(log_path, 0))
        if any(screen != "null" for screen in p1_screens_after[len(p1_screens_before):]):
            raise RuntimeError("Player 1 screen changed from Player 2 input")
        print("closing Player 2 inventory with START")
        pad2.tap(DRAGONRISE_VIRTUAL["start_button"], 0.35)
        _wait_for(lambda: last_screen(2) == "null", 10.0, "Player 2 inventory to close")
        time.sleep(0.5)

        print("checking Player 1/2 left/right movement after join")
        p1_before_p2_move = state(1)
        p2_left_before = state(2)
        pad2.axis(0, -30000)
        pad2.syn()
        time.sleep(1.2)
        p2_left_held = state(2)
        pad2.axis(0, 0)
        pad2.syn()
        time.sleep(0.5)
        p2_left_after = state(2)
        check_strafe("Player 2 left", p2_left_before, p2_left_held, p2_left_after, +1)
        if hdist(state(1), p1_before_p2_move) > 0.05:
            raise RuntimeError("Player 1 moved from Player 2 left input")

        p2_right_before = state(2)
        pad2.axis(0, 30000)
        pad2.syn()
        time.sleep(1.2)
        p2_right_held = state(2)
        pad2.axis(0, 0)
        pad2.syn()
        time.sleep(0.5)
        p2_right_after = state(2)
        check_strafe("Player 2 right", p2_right_before, p2_right_held, p2_right_after, -1)
        if hdist(state(1), p1_before_p2_move) > 0.05:
            raise RuntimeError("Player 1 moved from Player 2 right input")

        p1_before = state(1)
        pad1.axis(0, -30000)
        pad1.syn()
        time.sleep(1.0)
        p1_left_held = state(1)
        pad1.axis(0, 0)
        pad1.syn()
        time.sleep(0.5)
        p1_left_after = state(1)
        check_strafe("Player 1 left after join", p1_before, p1_left_held, p1_left_after, +1)
        if hdist(state(2), p2_right_after) > 0.05:
            raise RuntimeError("Player 2 moved from Player 1 left input")

        p1_before_r = state(1)
        pad1.axis(0, 30000)
        pad1.syn()
        time.sleep(1.0)
        p1_right_held = state(1)
        pad1.axis(0, 0)
        pad1.syn()
        time.sleep(0.5)
        p1_right_after = state(1)
        check_strafe("Player 1 right after join", p1_before_r, p1_right_held, p1_right_after, -1)
        if hdist(state(2), p2_right_after) > 0.05:
            raise RuntimeError("Player 2 moved from Player 1 right input")

        p1_before_p2_check = state(1)
        p2_yaw_before = p2_right_after[3]
        pad2.axis(3, 30000)
        pad2.syn()
        time.sleep(1.2)
        pad2.axis(3, 0)
        pad2.syn()
        time.sleep(0.5)
        p1_after_look = state(1)
        p2_after_look = state(2)
        p2_yaw_delta = abs(p2_after_look[3] - p2_yaw_before)
        p1_yaw_delta = abs(p1_after_look[3] - p1_before_p2_check[3])
        if p2_yaw_delta < 3.0:
            raise RuntimeError(
                f"Player 2 camera did not turn with right stick (yaw delta={p2_yaw_delta:.2f})"
            )
        if p1_yaw_delta > 0.5:
            raise RuntimeError(
                f"Player 1 camera turned from Player 2 input (yaw delta={p1_yaw_delta:.2f})"
            )

        _wait_for(
            lambda: "keyboard blocked=" in _log_text(log_path, 0),
            5.0,
            "keyboard block probe",
        )
        kb_line = [line for line in _log_text(log_path, 0).splitlines()
                   if "keyboard blocked=" in line][-1]
        if "keyboard blocked=true" not in kb_line:
            raise RuntimeError(f"keyboard was not blocked: {kb_line}")
        p1_kb_before = state(1)
        p2_kb_before = state(2)
        time.sleep(1.0)
        p1_kb_after = state(1)
        p2_kb_after = state(2)
        if hdist(p1_kb_after, p1_kb_before) > 0.05:
            raise RuntimeError("keyboard input moved Player 1")
        if hdist(p2_kb_after, p2_kb_before) > 0.05:
            raise RuntimeError("keyboard input moved Player 2")

        _wait_for(
            lambda: "mouse free=" in _log_text(log_path, 0),
            5.0,
            "mouse block probe",
        )
        mouse_line = [line for line in _log_text(log_path, 0).splitlines()
                      if "mouse free=" in line][-1]
        if "mouse free=true deltaZero=true" not in mouse_line:
            raise RuntimeError(f"mouse was not free/blocked: {mouse_line}")

        print("checking Player 2 stops after releasing stick")
        time.sleep(0.5)
        p2_stop_a = state(2)
        time.sleep(1.0)
        p2_stop_b = state(2)
        if hdist(p2_stop_b, p2_stop_a) > 0.3:
            raise RuntimeError("Player 2 kept walking after stick release")
        if abs(p2_stop_b[5]) > 0.1 or abs(p2_stop_b[6]) > 0.1:
            raise RuntimeError(f"Player 2 movement stuck after release: {p2_stop_b[5:]}")

        print("checking Player 2 movement stops when opening/closing inventory while strafing")
        pad2.axis(0, -30000)
        pad2.syn()
        time.sleep(0.8)
        pad2.tap(DRAGONRISE_VIRTUAL["y_button"], 0.35)
        _wait_for(lambda: last_screen(2) not in (None, "null"), 8.0, "Player 2 inventory while moving")
        pad2.axis(0, 0)
        pad2.syn()
        time.sleep(0.4)
        pad2.tap(DRAGONRISE_VIRTUAL["start_button"], 0.35)
        _wait_for(lambda: last_screen(2) == "null", 8.0, "Player 2 inventory close while moving")
        time.sleep(0.8)
        p2_after_screen_a = state(2)
        time.sleep(1.0)
        p2_after_screen_b = state(2)
        if hdist(p2_after_screen_b, p2_after_screen_a) > 0.3:
            raise RuntimeError("Player 2 kept walking after inventory close")
        if abs(p2_after_screen_b[5]) > 0.1 or abs(p2_after_screen_b[6]) > 0.1:
            raise RuntimeError(
                f"Player 2 movement stuck after inventory close: {p2_after_screen_b[5:]}"
            )
        print("checking explicit keyboard assignment per screen")
        _focus_window("Minecraft")
        keyboard = VirtualKeyboard()
        keyboards.append(keyboard)
        keyboard_path = game / "config" / DEVICE_CONFIG_NAME
        aliases_controllers = [
            {
                "guid": "030000004c0500006802000011810000",
                "name": "Sony PLAYSTATION(R)3 Controller",
                "sdl_name": "PS3 Controller",
            },
            {
                "guid": "03000000790000000600000010010000",
                "name": "DragonRise Inc. Generic USB Joystick",
                "sdl_name": "DragonRise Inc. Generic USB Joystick",
            },
        ]
        # Assign keyboard to screen 1, DragonRise to screen 2.
        write_text(
            keyboard_path,
            render_device_config(
                {
                    "screen1": "keyboard",
                    "screen2": "controller:03000000790000000600000010010000",
                },
                aliases_controllers,
            ),
        )
        time.sleep(1.0)
        p1_kb0 = state(1)
        p2_kb0 = state(2)
        keyboard.key(KEY_W, True)
        time.sleep(1.2)
        p1_kb_held = state(1)
        keyboard.key(KEY_W, False)
        time.sleep(0.7)
        p1_kb_after = state(1)
        if p1_kb_held[5] < 0.5:
            raise RuntimeError(
                f"keyboard assigned to screen 1 did not move Player 1 (move={p1_kb_held[5:]})"
            )
        if abs(p1_kb_after[5]) > 0.1 or abs(p1_kb_after[6]) > 0.1:
            raise RuntimeError("keyboard movement stuck after release")
        assert_no_input("keyboard W on screen 1", 2)
        p1_kb_d0 = state(1)
        p2_kb_d0 = state(2)
        keyboard.key(KEY_D, True)
        time.sleep(1.0)
        p1_kb_d = state(1)
        keyboard.key(KEY_D, False)
        time.sleep(0.7)
        p1_kb_d_after = state(1)
        check_strafe("keyboard screen 1 D/right", p1_kb_d0, p1_kb_d, p1_kb_d_after, -1)
        assert_no_input("keyboard D on screen 1", 2)
        p1_kb_a0 = state(1)
        p2_kb_a0 = state(2)
        keyboard.key(KEY_A, True)
        time.sleep(1.0)
        p1_kb_a = state(1)
        keyboard.key(KEY_A, False)
        time.sleep(0.7)
        p1_kb_a_after = state(1)
        check_strafe("keyboard screen 1 A/left", p1_kb_a0, p1_kb_a, p1_kb_a_after, +1)
        assert_no_input("keyboard A on screen 1", 2)
        keyboard.tap(KEY_E, 0.35)
        _wait_for(lambda: last_screen(1) not in (None, "null"), 8.0, "keyboard inventory on Player 1")
        if last_screen(2) not in (None, "null"):
            raise RuntimeError("keyboard inventory opened on Player 2")
        keyboard.tap(KEY_ESC, 0.35)
        _wait_for(lambda: last_screen(1) == "null", 8.0, "keyboard inventory close on Player 1")

        # Assign keyboard to screen 2, PS3 to screen 1.
        write_text(
            keyboard_path,
            render_device_config(
                {
                    "screen1": "controller:030000004c0500006802000011810000",
                    "screen2": "keyboard",
                },
                aliases_controllers,
            ),
        )
        time.sleep(1.0)
        p1_kb2_0 = state(1)
        p2_kb2_0 = state(2)
        keyboard.key(KEY_D, True)
        time.sleep(1.2)
        p2_kb2_held = state(2)
        keyboard.key(KEY_D, False)
        time.sleep(0.7)
        p2_kb2_after = state(2)
        check_strafe("keyboard screen 2 D/right", p2_kb2_0, p2_kb2_held, p2_kb2_after, -1)
        assert_no_input("keyboard D on screen 2", 1)
        p2_kb3_0 = state(2)
        p1_kb3_0 = state(1)
        keyboard.key(KEY_A, True)
        time.sleep(1.0)
        p2_kb3_held = state(2)
        keyboard.key(KEY_A, False)
        time.sleep(0.7)
        p2_kb3_after = state(2)
        check_strafe("keyboard screen 2 A/left", p2_kb3_0, p2_kb3_held, p2_kb3_after, +1)
        assert_no_input("keyboard A on screen 2", 1)

        # Swapped controller assignment: PS3 (screen 1) stays isolated while
        # DragonRise controls only screen 2.
        pad1.axis(0, 30000)
        pad1.syn()
        time.sleep(1.0)
        pad1.axis(0, 0)
        pad1.syn()
        time.sleep(0.5)
        if abs(state(1)[6]) > 0.1:
            raise RuntimeError("PS3 strafe stuck on screen 1 after swapped assignment")
        print("PASS split-screen START join, per-player input isolation, explicit device assignment, keyboard block and stop checks")
    finally:
        if processes:
            _stop_processes(processes)
        _stop_instance_clients(instance)
        for pad in pads:
            pad.close()
        for keyboard in keyboards:
            keyboard.close()
        for path, backup in backups.items():
            if backup is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(backup)
        import shutil
        shutil.rmtree(game / "saves" / "Duo Test", ignore_errors=True)
