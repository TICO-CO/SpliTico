"""Linux uinput virtual gamepads for automated controller tests."""

from __future__ import annotations

import fcntl
import os
import struct
import time
from pathlib import Path

UI_DEV_CREATE = 0x5501
UI_DEV_DESTROY = 0x5502
UI_DEV_SETUP = 0x405C5503
UI_ABS_SETUP = 0x401C5504
UI_SET_EVBIT = 0x40045564
UI_SET_KEYBIT = 0x40045565
UI_SET_ABSBIT = 0x40045567
EV_SYN = 0
EV_KEY = 1
EV_ABS = 3

BTN_SOUTH = 0x130
BTN_NORTH = 0x133
BTN_C = 0x132
BTN_CODES = list(range(0x130, 0x13F))
ABS_CODES = range(6)


class VirtualPad:
    def __init__(
        self,
        name: str,
        bus: int,
        vendor: int,
        product: int,
        version: int,
    ) -> None:
        uinput = Path("/dev/uinput")
        if not uinput.exists():
            raise RuntimeError("virtual controller test requires /dev/uinput")
        try:
            self.fd = os.open(uinput, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise RuntimeError(f"cannot open /dev/uinput: {exc}") from exc
        try:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_ABS)
            for code in BTN_CODES:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            for code in ABS_CODES:
                fcntl.ioctl(self.fd, UI_SET_ABSBIT, code)
                setup = struct.pack("<H2x6i", code, 0, -32768, 32767, 0, 0, 0)
                fcntl.ioctl(self.fd, UI_ABS_SETUP, setup)
            setup = struct.pack(
                "<HHHH80sI", bus, vendor, product, version, name.encode()[:80], 0
            )
            fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError as exc:
            os.close(self.fd)
            raise RuntimeError(f"cannot create virtual controller: {exc}") from exc
        time.sleep(0.4)
        for code in ABS_CODES:
            self.axis(code, 0)
        self.syn()

    def _emit(self, ev_type: int, code: int, value: int) -> None:
        now = time.time()
        seconds = int(now)
        micros = int((now - seconds) * 1_000_000)
        os.write(self.fd, struct.pack("llHHi", seconds, micros, ev_type, code, value))

    def axis(self, code: int, value: int) -> None:
        self._emit(EV_ABS, code, int(value))

    def button(self, code: int, pressed: bool) -> None:
        self._emit(EV_KEY, code, 1 if pressed else 0)

    def syn(self) -> None:
        self._emit(EV_SYN, 0, 0)

    def tap(self, code: int, duration: float = 0.35) -> None:
        self.button(code, True)
        self.syn()
        time.sleep(duration)
        self.button(code, False)
        self.syn()

    def close(self) -> None:
        fd = getattr(self, "fd", None)
        if fd is None:
            return
        try:
            fcntl.ioctl(fd, UI_DEV_DESTROY)
        except OSError:
            pass
        os.close(fd)
        self.fd = None

    def __enter__(self) -> "VirtualPad":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


# GUIDs match entries in Legacy4J's gamecontrollerdb.txt, giving stable
# controller names to select without touching physical controllers.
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
XBOX_PROFILE = {
    "name": "Virtual Xbox",
    "bus": 0x0003,
    "vendor": 0x045E,
    "product": 0x028E,
    "version": 0x0110,
    "mapping_name": "Xbox 360 Controller",
    # SDL's built-in Xbox 360 mapping: start:b11, y:b4.
    "start_button": 0x130 + 11,
    "y_button": 0x130 + 4,
}
PS4_PROFILE = {
    "name": "Virtual PS4",
    "bus": 0x0003,
    "vendor": 0x054C,
    "product": 0x0BA0,
    "version": 0x8111,
    "mapping_name": "PS4 Controller",
    # PS4 mapping start:b9, y:b2.
    "start_button": 0x130 + 9,
    "y_button": BTN_C,
}


def create_pad(profile: dict) -> VirtualPad:
    return VirtualPad(
        profile["name"],
        profile["bus"],
        profile["vendor"],
        profile["product"],
        profile["version"],
    )


def profile_guid(profile: dict) -> str:
    """SDL GUID for a virtual pad profile (matches Linux controllerdb entries)."""
    def le16(value: int) -> str:
        text = f"{value:04x}"
        return text[2:4] + text[0:2]

    return (
        f"{le16(profile['bus'])}0000{le16(profile['vendor'])}0000"
        f"{le16(profile['product'])}0000{le16(profile['version'])}0000"
    )


# Linux evdev key codes (USB HID usage -> evdev codes).
KEY_ESC = 1
KEY_W = 17
KEY_E = 18
KEY_A = 30
KEY_S = 31
KEY_D = 32
KEY_SPACE = 57
KEY_RETURN = 28
KEY_UP = 103
KEY_LEFT = 105
KEY_RIGHT = 106
KEY_DOWN = 108


class VirtualKeyboard:
    """uinput keyboard for automated per-screen keyboard assignment tests."""

    def __init__(self, name: str = "MCSplit Virtual Keyboard") -> None:
        uinput = Path("/dev/uinput")
        if not uinput.exists():
            raise RuntimeError("virtual keyboard test requires /dev/uinput")
        try:
            self.fd = os.open(uinput, os.O_WRONLY | os.O_NONBLOCK)
        except OSError as exc:
            raise RuntimeError(f"cannot open /dev/uinput: {exc}") from exc
        keys = [
            KEY_ESC, KEY_W, KEY_E, KEY_A, KEY_S, KEY_D, KEY_SPACE,
            KEY_RETURN, KEY_UP, KEY_LEFT, KEY_RIGHT, KEY_DOWN,
        ]
        try:
            fcntl.ioctl(self.fd, UI_SET_EVBIT, EV_KEY)
            for code in keys:
                fcntl.ioctl(self.fd, UI_SET_KEYBIT, code)
            setup = struct.pack(
                "<HHHH80sI", 0x0003, 0x1234, 0x5678, 0x0001, name.encode()[:80], 0
            )
            fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
        except OSError as exc:
            os.close(self.fd)
            raise RuntimeError(f"cannot create virtual keyboard: {exc}") from exc
        time.sleep(0.5)

    def _emit(self, ev_type: int, code: int, value: int) -> None:
        now = time.time()
        seconds = int(now)
        micros = int((now - seconds) * 1_000_000)
        os.write(self.fd, struct.pack("llHHi", seconds, micros, ev_type, code, value))

    def key(self, code: int, pressed: bool) -> None:
        self._emit(EV_KEY, code, 1 if pressed else 0)
        self._emit(EV_SYN, 0, 0)

    def hold(self, code: int, duration: float) -> None:
        self.key(code, True)
        time.sleep(duration)
        self.key(code, False)

    def tap(self, code: int, duration: float = 0.3) -> None:
        self.hold(code, duration)

    def close(self) -> None:
        fd = getattr(self, "fd", None)
        if fd is None:
            return
        try:
            fcntl.ioctl(fd, UI_DEV_DESTROY)
        except OSError:
            pass
        os.close(fd)
        self.fd = None

    def __enter__(self) -> "VirtualKeyboard":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
