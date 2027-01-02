"""Place both duo Minecraft windows borderless, stacked on one i3 output."""

from __future__ import annotations

import json
import shutil
import subprocess
import time


def i3_available() -> bool:
    return shutil.which("i3-msg") is not None


def _run_i3(*args: str, timeout: float = 5.0) -> str | None:
    try:
        result = subprocess.run(
            ["i3-msg", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def i3_outputs() -> list[dict]:
    raw = _run_i3("-t", "get_outputs")
    if not raw:
        return []
    try:
        outputs = json.loads(raw)
    except json.JSONDecodeError:
        return []
    active = [
        output
        for output in outputs
        if isinstance(output, dict)
        and output.get("active")
        and isinstance(output.get("rect"), dict)
        and output["rect"].get("width", 0) > 0
        and output["rect"].get("height", 0) > 0
    ]
    active.sort(key=lambda output: (output["rect"].get("x", 0), output["rect"].get("y", 0)))
    return active


def choose_output(outputs: list[dict], output_name: str | None = None) -> dict | None:
    if not outputs:
        return None
    if output_name:
        for output in outputs:
            if output.get("name") == output_name:
                return output
        return None
    for output in outputs:
        if output.get("primary"):
            return output
    return outputs[0]


def _i3_tree() -> dict | None:
    raw = _run_i3("-t", "get_tree")
    if not raw:
        return None
    try:
        tree = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return tree if isinstance(tree, dict) else None


def _walk_nodes(node: dict):
    yield node
    for key in ("nodes", "floating_nodes"):
        for child in node.get(key) or []:
            if isinstance(child, dict):
                yield from _walk_nodes(child)


def i3_command(command: str) -> bool:
    raw = _run_i3(command)
    if raw is None:
        return False
    try:
        results = json.loads(raw)
    except json.JSONDecodeError:
        return False
    return bool(results) and all(item.get("success") for item in results if isinstance(item, dict))


def set_bar_mode(mode: str) -> None:
    if i3_available():
        i3_command(f"bar mode {mode}")


def is_minecraft_node(node: dict) -> bool:
    if not node.get("window"):
        return False
    props = node.get("window_properties") or {}
    text = " ".join(
        str(value)
        for value in (
            node.get("name"),
            props.get("class"),
            props.get("instance"),
            props.get("title"),
        )
        if value
    ).lower()
    return "minecraft" in text


def minecraft_window_ids() -> set[int]:
    tree = _i3_tree()
    if tree is None:
        return set()
    return {
        int(node["window"])
        for node in _walk_nodes(tree)
        if is_minecraft_node(node)
    }


def new_minecraft_windows(known_windows: set[int]) -> list[int]:
    tree = _i3_tree()
    if tree is None:
        return []
    windows = {
        int(node["window"])
        for node in _walk_nodes(tree)
        if node.get("window")
        and int(node["window"]) not in known_windows
        and is_minecraft_node(node)
    }
    return sorted(windows)


def wait_for_new_windows(
    known_windows: set[int],
    count: int = 2,
    timeout: float = 90.0,
) -> list[int]:
    deadline = time.monotonic() + timeout
    windows: list[int] = []
    while time.monotonic() < deadline:
        windows = new_minecraft_windows(known_windows)
        if len(windows) >= count:
            return windows[:count]
        time.sleep(0.3)
    return windows


def place_window(
    window_id: int,
    slot: int,
    outputs: list[dict],
    output_name: str | None = None,
    total_slots: int = 2,
) -> bool:
    output = choose_output(outputs, output_name)
    if output is None:
        return False
    total_slots = max(1, int(total_slots))
    slot = max(0, min(int(slot), total_slots - 1))
    name = str(output.get("name", ""))
    rect = output["rect"]
    width = int(rect["width"])
    total_height = int(rect["height"])
    top = total_height * slot // total_slots
    bottom = total_height * (slot + 1) // total_slots
    height = bottom - top
    x = int(rect["x"])
    y = int(rect["y"]) + top
    commands = [
        f'[id="{window_id}"] floating enable',
        f'[id="{window_id}"] border none',
        f'[id="{window_id}"] move to output "{name}"',
        f'[id="{window_id}"] resize set {width} {height}',
        f'[id="{window_id}"] move position {x} {y}',
    ]
    return all(i3_command(command) for command in commands)
