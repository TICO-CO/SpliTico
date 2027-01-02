"""Raw evdev axis diagnostic for a controller (used to derive SDL mappings)."""

from __future__ import annotations

import fcntl
import os
import re
import select
import struct
import time
from pathlib import Path

from .util import read_text

ABS_CODES = {
    0: "ABS_X",
    1: "ABS_Y",
    2: "ABS_Z",
    3: "ABS_RX",
    4: "ABS_RY",
    5: "ABS_RZ",
    6: "ABS_THROTTLE",
    7: "ABS_RUDDER",
    16: "ABS_HAT0X",
    17: "ABS_HAT0Y",
}
EV_ABS = 3
EVIOCGABS = 0x80184540


def _event_device(name_substring: str) -> tuple[str, str]:
    devices = Path("/proc/bus/input/devices")
    if not devices.is_file():
        raise RuntimeError("cannot read /proc/bus/input/devices")
    needle = name_substring.lower()
    candidates: list[tuple[int, str, str]] = []
    for block in read_text(devices).split("\n\n"):
        fields = dict(re.findall(r"^([NIH]): (.*)$", block, re.M))
        name = fields.get("N", "").strip()
        if name.startswith("Name="):
            name = name[5:]
        name = name.strip().strip('"')
        handlers = fields.get("H", "").strip()
        if handlers.startswith("Handlers="):
            handlers = handlers[len("Handlers="):]
        if needle not in name.lower():
            continue
        match = re.search(r"\bevent(\d+)\b", handlers)
        if not match:
            continue
        score = 0
        if re.search(r"\bjs\d+\b", handlers):
            score += 2
        if name.lower() == needle:
            score += 1
        candidates.append((score, name, f"/dev/input/event{match.group(1)}"))
    if not candidates:
        raise RuntimeError(f"controller not found: {name_substring!r}")
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, name, path = candidates[0]
    return name, path


def _abs_range(fd: int, code: int) -> tuple[int, int, int]:
    try:
        raw = fcntl.ioctl(fd, EVIOCGABS + code, b"\0" * 24)
        value, minimum, maximum, _fuzz, _flat, _res = struct.unpack("6i", raw)
        return value, minimum, maximum
    except OSError:
        return 0, 0, 0


def run_controller_test(name_substring: str = "DragonRise", seconds: float = 30.0) -> None:
    name, device = _event_device(name_substring)
    print(f"controller: {name}")
    print(f"device:     {device}")
    print(f"listening for {seconds:.0f}s - move the left stick through left/right/up/down")
    fd = os.open(device, os.O_RDONLY | os.O_NONBLOCK)
    frame = struct.calcsize("llHHi")
    ranges = {code: _abs_range(fd, code) for code in ABS_CODES}
    seen: dict[int, list[int]] = {code: [] for code in ABS_CODES}
    deadline = time.monotonic() + seconds
    try:
        while time.monotonic() < deadline:
            ready, _, _ = select.select([fd], [], [], 0.25)
            if not ready:
                continue
            try:
                data = os.read(fd, frame)
            except BlockingIOError:
                continue
            if len(data) < frame:
                continue
            _sec, _usec, ev_type, code, value = struct.unpack("llHHi", data)
            if ev_type != EV_ABS or code not in ABS_CODES:
                continue
            if code not in (0, 1, 2, 3, 4, 5):
                continue
            _cur, minimum, maximum = ranges.get(code, (0, 0, 0))
            span = max(1, maximum - minimum)
            # Normalize around the axis midpoint into [-1, 1].
            normalized = 2.0 * (value - minimum) / span - 1.0
            if abs(normalized) < 0.15:
                continue
            seen[code].append(value)
            print(
                f"{time.strftime('%H:%M:%S')} {ABS_CODES[code]:6} raw={value:4} "
                f"range=[{minimum},{maximum}] norm={normalized:+.2f}",
                flush=True,
            )
    finally:
        os.close(fd)
    print("--- summary")
    for code, values in seen.items():
        if values:
            print(
                f"{ABS_CODES[code]}: count={len(values)} min={min(values)} max={max(values)}"
            )
