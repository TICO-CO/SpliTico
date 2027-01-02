"""Controller detection and interactive SDL3 mapping wizard."""

from __future__ import annotations

import ctypes
import re
import time
import zipfile
from pathlib import Path

from .config import CACHE, CONTROLLERDB, PACK, WORK, sdl_mappings
from .util import read_text, write_text


def _le16(value: int) -> str:
    text = f"{value:04x}"
    return text[2:4] + text[0:2]


def normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", name).strip().lower()


def legacy_mapping_names() -> dict[str, str]:
    """Map SDL GUIDs to the controller names Legacy4J/Jamepad reports."""
    lines = sdl_mappings()
    legacy = next((mod for mod in PACK["mods"] if mod["name"] == "Legacy4J"), None)
    if legacy:
        candidates = []
        if legacy.get("local"):
            candidates.append(Path(__file__).resolve().parent.parent / legacy["local"])
        candidates += [
            CACHE / legacy["file"],
            WORK / "mods" / legacy["file"],
        ]
        for path in candidates:
            if not path.is_file():
                continue
            try:
                with zipfile.ZipFile(path) as archive:
                    embedded = archive.read("assets/legacy/gamecontrollerdb.txt").decode(
                        "utf-8", errors="replace"
                    )
                lines = embedded.splitlines() + lines
                break
            except (OSError, KeyError, zipfile.BadZipFile):
                continue
    names: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split(",", 2)
        if len(parts) < 2:
            continue
        guid = parts[0].strip().lower()
        if re.fullmatch(r"[0-9a-f]{32}", guid):
            names[guid] = parts[1].strip()
    return names


def find_controllers() -> list[dict]:
    devs = Path("/proc/bus/input/devices")
    if not devs.is_file():
        return []
    mapping_names = legacy_mapping_names()
    mapped_guids = {line.split(",", 1)[0].strip().lower() for line in sdl_mappings()}
    controllers = []
    for block in read_text(devs).split("\n\n"):
        fields = dict(re.findall(r"^([NIH]): (.*)$", block, re.M))
        name = fields.get("N", "").strip()
        if name.startswith("Name="):
            name = name[5:]
        name = name.strip().strip('"')
        handlers = fields.get("H", "").strip()
        if handlers.startswith("Handlers="):
            handlers = handlers[len("Handlers="):]
        if not name or not re.search(r"\bjs\d+\b", handlers):
            continue
        info = fields.get("I", "")
        ident = dict(re.findall(r"(Bus|Vendor|Product|Version)=([0-9a-fA-F]+)", info))
        guid = ""
        if len(ident) == 4:
            guid = (
                f"{_le16(int(ident['Bus'], 16))}0000{_le16(int(ident['Vendor'], 16))}0000"
                f"{_le16(int(ident['Product'], 16))}0000{_le16(int(ident['Version'], 16))}0000"
            )
        sdl_name = mapping_names.get(guid.lower(), "") if guid else ""
        controllers.append(
            {
                "name": name.strip(),
                "sdl_name": sdl_name,
                "handlers": handlers.strip(),
                "guid": guid,
                "mapped": bool(sdl_name) or (guid.lower() in mapped_guids if guid else False),
            }
        )
    return controllers


def sdl3_lib() -> ctypes.CDLL:
    """Load the SDL3 build bundled inside Splitscreen Co-op (same one the game uses)."""
    dest = WORK / "sdl3" / "libSDL3.so"
    if not dest.is_file():
        mod = next(mod for mod in PACK["mods"] if mod["name"].lower().startswith("splitscreen"))
        jar = CACHE / mod["file"]
        if not jar.is_file():
            raise RuntimeError("Splitscreen Co-op jar missing; run ./mcsplit.py bootstrap")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(jar) as archive:
            dest.write_bytes(archive.read("natives/linux-x64/libSDL3.so"))
        dest.chmod(0o755)
    sdl = ctypes.CDLL(str(dest))
    sdl.SDL_Init.argtypes = [ctypes.c_uint]
    sdl.SDL_Init.restype = ctypes.c_int
    sdl.SDL_Quit.argtypes = []
    sdl.SDL_GetError.restype = ctypes.c_char_p
    sdl.SDL_UpdateJoysticks.argtypes = []
    sdl.SDL_GetJoysticks.argtypes = [ctypes.POINTER(ctypes.c_int)]
    sdl.SDL_GetJoysticks.restype = ctypes.POINTER(ctypes.c_uint32)
    sdl.SDL_free.argtypes = [ctypes.c_void_p]
    sdl.SDL_GetJoystickNameForID.argtypes = [ctypes.c_uint32]
    sdl.SDL_GetJoystickNameForID.restype = ctypes.c_char_p
    sdl.SDL_OpenJoystick.argtypes = [ctypes.c_uint32]
    sdl.SDL_OpenJoystick.restype = ctypes.c_void_p
    sdl.SDL_CloseJoystick.argtypes = [ctypes.c_void_p]
    sdl.SDL_GetJoystickAxis.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickAxis.restype = ctypes.c_int16
    sdl.SDL_GetJoystickButton.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickButton.restype = ctypes.c_bool
    sdl.SDL_GetJoystickHat.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sdl.SDL_GetJoystickHat.restype = ctypes.c_uint8
    sdl.SDL_AddGamepadMapping.argtypes = [ctypes.c_char_p]
    sdl.SDL_AddGamepadMapping.restype = ctypes.c_int
    sdl.SDL_IsGamepad.argtypes = [ctypes.c_uint32]
    sdl.SDL_IsGamepad.restype = ctypes.c_bool
    return sdl


def sdl_joysticks(sdl: ctypes.CDLL) -> list[tuple[int, str]]:
    count = ctypes.c_int(0)
    ptr = sdl.SDL_GetJoysticks(ctypes.byref(count))
    try:
        ids = [ptr[i] for i in range(count.value)] if ptr else []
    finally:
        if ptr:
            sdl.SDL_free(ptr)
    return [(index, (sdl.SDL_GetJoystickNameForID(index) or b"").decode(errors="replace")) for index in ids]


def save_sdl_mapping(guid: str, line: str) -> None:
    lines = read_text(CONTROLLERDB).splitlines() if CONTROLLERDB.is_file() else []
    replaced = False
    for index, existing in enumerate(lines):
        stripped = existing.strip()
        if (
            stripped
            and not stripped.startswith("#")
            and stripped.split(",", 1)[0].lower() == guid.lower()
        ):
            lines[index] = line
            replaced = True
            break
    if not replaced:
        lines.append(line)
    write_text(CONTROLLERDB, "\n".join(lines) + "\n")


def check_mappings() -> int:
    """Validate controllerdb.txt with SDL3; return the number of failed mappings."""
    sdl = sdl3_lib()
    mappings = sdl_mappings()
    if not mappings:
        raise RuntimeError("controllerdb.txt has no mappings")
    if not sdl.SDL_Init(0x200 | 0x2000 | 0x4000):
        raise RuntimeError(f"SDL_Init failed: {sdl.SDL_GetError().decode()!r}")
    failed = 0
    try:
        for line in mappings:
            result = sdl.SDL_AddGamepadMapping(line.encode())
            label = line.split(",", 2)[:2]
            if result < 0:
                failed += 1
                print(f"FAIL    {', '.join(label)}: {sdl.SDL_GetError().decode()}")
            else:
                print(f"ok      {', '.join(label)} (mapping #{result})")
    finally:
        sdl.SDL_Quit()
    return failed


def map_controller(guid_override: str | None = None) -> None:
    """Interactive wizard: press each control, emit an SDL3 mapping line."""
    sdl = sdl3_lib()
    if not sdl.SDL_Init(0x200 | 0x2000 | 0x4000):
        raise RuntimeError(f"SDL_Init failed: {sdl.SDL_GetError().decode()!r}")
    js = None
    try:
        pads = sdl_joysticks(sdl)
        if not pads:
            raise RuntimeError("no controller found; connect the controller and retry")
        for index, (jid, name) in enumerate(pads, 1):
            print(f"{index}. {name} (id {jid})")
        choice = 1
        if len(pads) > 1:
            raw = input("Controller number [1]: ").strip() or "1"
            choice = int(raw)
        jid, name = pads[choice - 1]
        info = next(
            (controller for controller in find_controllers()
             if normalize_name(controller["name"]) == normalize_name(name)),
            None,
        )
        guid = (guid_override or (info or {}).get("guid") or "").lower()
        if not guid:
            raise RuntimeError("could not derive the SDL GUID; pass --guid <32 hex chars>")
        js = sdl.SDL_OpenJoystick(jid)
        if not js:
            raise RuntimeError(f"SDL_OpenJoystick failed: {sdl.SDL_GetError().decode()}")

        def snapshot() -> list[int]:
            return [sdl.SDL_GetJoystickAxis(js, index) for index in range(8)]

        sdl.SDL_UpdateJoysticks()
        base = snapshot()
        used_buttons: set[int] = set()

        def wait(prompt: str, check, timeout: float = 20.0):
            print(f"  {prompt} ... ", end="", flush=True)
            started = time.monotonic()
            while time.monotonic() - started < timeout:
                sdl.SDL_UpdateJoysticks()
                result = check()
                if result is not None:
                    print("ok")
                    release_deadline = time.monotonic() + 3.0
                    while time.monotonic() < release_deadline:
                        sdl.SDL_UpdateJoysticks()
                        if check() is None:
                            break
                        time.sleep(0.02)
                    return result
                time.sleep(0.01)
            raise RuntimeError(f"timed out waiting for: {prompt}")

        def capture_axis(prompt: str, axis_positive_normal: bool) -> str:
            def moved():
                current = snapshot()
                best = max(range(8), key=lambda index: abs(current[index] - base[index]))
                delta = current[best] - base[best]
                return (best, delta) if abs(delta) > 12000 else None

            axis, delta = wait(prompt, moved)
            # Sticks: up is negative, right is positive. Triggers: pressed is high.
            normal = (delta > 0) == axis_positive_normal
            return f"a{axis}" + ("" if normal else "~")

        def capture_button(prompt: str) -> int:
            def pressed():
                for index in range(16):
                    if index not in used_buttons and sdl.SDL_GetJoystickButton(js, index):
                        return index
                return None

            button = wait(prompt, pressed)
            used_buttons.add(button)
            return button

        def capture_direction(prompt: str, mask: int) -> str:
            def active():
                if sdl.SDL_GetJoystickHat(js, 0) & mask:
                    return "hat"
                for index in range(16):
                    if index not in used_buttons and sdl.SDL_GetJoystickButton(js, index):
                        return f"button:{index}"
                return None

            result = wait(prompt, active)
            if result == "hat":
                return f"h0.{mask}"
            button = int(result.split(":")[1])
            used_buttons.add(button)
            return f"b{button}"

        def capture_trigger(prompt: str) -> str:
            def pressed():
                for index in range(16):
                    if index not in used_buttons and sdl.SDL_GetJoystickButton(js, index):
                        return ("b", index)
                current = snapshot()
                best = max(range(8), key=lambda index: abs(current[index] - base[index]))
                if abs(current[best] - base[best]) > 12000:
                    return ("a", best, current[best] - base[best])
                return None

            result = wait(prompt, pressed)
            if result[0] == "b":
                used_buttons.add(result[1])
                return f"b{result[1]}"
            return f"a{result[1]}" + ("" if result[2] > 0 else "~")

        print("Press the requested control on the controller (20s per step).")
        leftx = capture_axis("Hold LEFT stick fully RIGHT", True)
        lefty = capture_axis("Hold LEFT stick fully UP", False)
        rightx = capture_axis("Hold RIGHT stick fully RIGHT", True)
        righty = capture_axis("Hold RIGHT stick fully UP", False)
        buttons = {}
        for logical, label in [
            ("a", "Press A / Cross"),
            ("b", "Press B / Circle"),
            ("x", "Press X / Square"),
            ("y", "Press Y / Triangle"),
            ("back", "Press Back / Select / Share"),
            ("start", "Press Start / Options"),
            ("leftshoulder", "Press LB / L1"),
            ("rightshoulder", "Press RB / R1"),
            ("leftstick", "Press LEFT stick (L3)"),
            ("rightstick", "Press RIGHT stick (R3)"),
        ]:
            buttons[logical] = capture_button(label)
        lefttrigger = capture_trigger("Press and hold LEFT trigger fully (LT / L2)")
        righttrigger = capture_trigger("Press and hold RIGHT trigger fully (RT / R2)")
        dpad = {
            "dpup": capture_direction("Press D-pad UP", 0x01),
            "dpdown": capture_direction("Press D-pad DOWN", 0x04),
            "dpleft": capture_direction("Press D-pad LEFT", 0x08),
            "dpright": capture_direction("Press D-pad RIGHT", 0x02),
        }
        fields = [
            f"a:b{buttons['a']}",
            f"b:b{buttons['b']}",
            f"x:b{buttons['x']}",
            f"y:b{buttons['y']}",
            f"back:b{buttons['back']}",
            f"start:b{buttons['start']}",
            f"leftshoulder:b{buttons['leftshoulder']}",
            f"rightshoulder:b{buttons['rightshoulder']}",
            f"lefttrigger:{lefttrigger}",
            f"righttrigger:{righttrigger}",
            f"leftstick:b{buttons['leftstick']}",
            f"rightstick:b{buttons['rightstick']}",
            f"leftx:{leftx}",
            f"lefty:{lefty}",
            f"rightx:{rightx}",
            f"righty:{righty}",
            f"dpup:{dpad['dpup']}",
            f"dpdown:{dpad['dpdown']}",
            f"dpleft:{dpad['dpleft']}",
            f"dpright:{dpad['dpright']}",
        ]
        clean_name = normalize_name(name).title().replace("Usb", "USB")
        mapping = f"{guid},{clean_name},{','.join(fields)},platform:Linux,"
        result = sdl.SDL_AddGamepadMapping(mapping.encode())
        if result < 0:
            raise RuntimeError(f"SDL rejected the generated mapping: {sdl.SDL_GetError().decode()}")
        save_sdl_mapping(guid, mapping)
        print("\nSaved mapping to controllerdb.txt:")
        print(mapping)
        print("Apply it with: ./mcsplit.py setup --no-bootstrap")
    finally:
        if js:
            sdl.SDL_CloseJoystick(js)
        sdl.SDL_Quit()
