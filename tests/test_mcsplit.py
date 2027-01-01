"""Unit tests for mcsplit config, sessions, targets and launching."""

from __future__ import annotations

import ctypes
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mcsplit_core.config import sdl_config, sdl_mappings
from mcsplit_core.controllers import sdl3_lib
from mcsplit_core.duo import duo_instance_names, duo_launch_commands
from mcsplit_core.install import duo_mods
from mcsplit_core.install import (
    cfg_quote,
    has_forge_1122,
    parse_env_value,
    update_cfg_settings,
)
from mcsplit_core.launch import build_launch_env, launch_target
from mcsplit_core.session import detect_display_session
from mcsplit_core.targets import (
    Target,
    find_tlauncher_command,
    load_saved_target,
    save_target,
)
from mcsplit_core.util import merge_properties


class ConfigTests(unittest.TestCase):
    def test_env_value_roundtrip(self) -> None:
        env = {"SDL_GAMECONTROLLERCONFIG": "guid,pad,a:b0\nother,pad2,b:b1", "KEEP": "1"}
        raw = cfg_quote(json.dumps(env, separators=(",", ":")))
        self.assertEqual(parse_env_value(raw), env)
        self.assertEqual(parse_env_value(json.dumps(raw)), env)
        self.assertEqual(parse_env_value("not json"), {})

    def test_update_cfg_settings_preserves_user_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "instance.cfg"
            cfg.write_text(
                "[General]\n"
                "name=My Instance\n"
                "JvmArgs=-Dsplitscreen.sdl=on -Xmx2G\n"
                "Env=\"{}\"\n"
                "Custom=value\n"
                "\n"
                "[Other]\n"
                "JvmArgs=keep-me\n",
                encoding="utf-8",
            )
            update_cfg_settings(
                cfg,
                ("-Dsplitscreen.sdl=on",),
                {"SDL_GAMECONTROLLERCONFIG": "mapping", "REMOVE": None},
            )
            text = cfg.read_text(encoding="utf-8")
            self.assertIn("name=My Instance", text)
            self.assertIn("Custom=value", text)
            self.assertIn("[Other]\nJvmArgs=keep-me", text)
            self.assertIn("JvmArgs=-Dsplitscreen.sdl=on", text)
            env_line = next(line for line in text.splitlines() if line.startswith("Env="))
            self.assertEqual(parse_env_value(env_line.partition("=")[2]), {
                "SDL_GAMECONTROLLERCONFIG": "mapping"
            })

    def test_merge_properties_keeps_unrelated_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            props = Path(tmp) / "legacy4j.properties"
            props.write_text("controllerSupport=true\nother=keep\n", encoding="utf-8")
            merge_properties(props, {"controllerSupport": "false", "added": "yes"})
            text = props.read_text(encoding="utf-8")
            self.assertIn("controllerSupport=false", text)
            self.assertIn("other=keep", text)
            self.assertIn("added=yes", text)


class ControllerMappingTests(unittest.TestCase):
    """Exercise controllerdb.txt against SDL3 with a virtual DragonRise joystick."""

    def test_dragonrise_sdl_mapping(self) -> None:
        guid_prefix = "03000000790000000600000010010000,"
        line = next((item for item in sdl_mappings() if item.startswith(guid_prefix)), None)
        self.assertIsNotNone(line, "DragonRise mapping missing from controllerdb.txt")
        assert line is not None
        body = line.split(",", 1)[1]

        sdl = sdl3_lib()

        class Guid(ctypes.Structure):
            _fields_ = [("data", ctypes.c_uint8 * 16)]

        class Desc(ctypes.Structure):
            _fields_ = [
                ("version", ctypes.c_uint32),
                ("type", ctypes.c_uint16),
                ("padding", ctypes.c_uint16),
                ("vendor_id", ctypes.c_uint16),
                ("product_id", ctypes.c_uint16),
                ("naxes", ctypes.c_uint16),
                ("nbuttons", ctypes.c_uint16),
                ("nballs", ctypes.c_uint16),
                ("nhats", ctypes.c_uint16),
                ("ntouchpads", ctypes.c_uint16),
                ("nsensors", ctypes.c_uint16),
                ("padding2", ctypes.c_uint16 * 2),
                ("button_mask", ctypes.c_uint32),
                ("axis_mask", ctypes.c_uint32),
                ("name", ctypes.c_char_p),
                ("touchpads", ctypes.c_void_p),
                ("sensors", ctypes.c_void_p),
                ("userdata", ctypes.c_void_p),
                ("Update", ctypes.c_void_p),
                ("SetPlayerIndex", ctypes.c_void_p),
                ("Rumble", ctypes.c_void_p),
                ("RumbleTriggers", ctypes.c_void_p),
                ("SetLED", ctypes.c_void_p),
                ("SendEffect", ctypes.c_void_p),
                ("SetSensorsEnabled", ctypes.c_void_p),
                ("Cleanup", ctypes.c_void_p),
            ]

        sdl.SDL_Init.argtypes = [ctypes.c_uint32]
        sdl.SDL_Init.restype = ctypes.c_bool
        sdl.SDL_Quit.argtypes = []
        sdl.SDL_AttachVirtualJoystick.argtypes = [ctypes.POINTER(Desc)]
        sdl.SDL_AttachVirtualJoystick.restype = ctypes.c_uint32
        sdl.SDL_DetachVirtualJoystick.argtypes = [ctypes.c_uint32]
        sdl.SDL_GetJoystickGUIDForID.argtypes = [ctypes.c_uint32]
        sdl.SDL_GetJoystickGUIDForID.restype = Guid
        sdl.SDL_GUIDToString.argtypes = [Guid, ctypes.c_char_p, ctypes.c_int]
        sdl.SDL_GUIDToString.restype = ctypes.c_int
        sdl.SDL_OpenJoystick.argtypes = [ctypes.c_uint32]
        sdl.SDL_OpenJoystick.restype = ctypes.c_void_p
        sdl.SDL_OpenGamepad.argtypes = [ctypes.c_uint32]
        sdl.SDL_OpenGamepad.restype = ctypes.c_void_p
        sdl.SDL_SetJoystickVirtualAxis.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int16]
        sdl.SDL_SetJoystickVirtualAxis.restype = ctypes.c_bool
        sdl.SDL_SetJoystickVirtualButton.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_bool]
        sdl.SDL_SetJoystickVirtualButton.restype = ctypes.c_bool
        sdl.SDL_SetJoystickVirtualHat.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint8]
        sdl.SDL_SetJoystickVirtualHat.restype = ctypes.c_bool
        sdl.SDL_UpdateJoysticks.argtypes = []
        sdl.SDL_GetGamepadAxis.argtypes = [ctypes.c_void_p, ctypes.c_int]
        sdl.SDL_GetGamepadAxis.restype = ctypes.c_int16
        sdl.SDL_GetGamepadButton.argtypes = [ctypes.c_void_p, ctypes.c_int]
        sdl.SDL_GetGamepadButton.restype = ctypes.c_bool
        sdl.SDL_AddGamepadMapping.argtypes = [ctypes.c_char_p]
        sdl.SDL_AddGamepadMapping.restype = ctypes.c_int
        sdl.SDL_CloseGamepad.argtypes = [ctypes.c_void_p]
        sdl.SDL_CloseJoystick.argtypes = [ctypes.c_void_p]

        self.assertTrue(sdl.SDL_Init(0x200 | 0x2000))
        jid = 0
        js = gp = None
        try:
            desc = Desc()
            desc.version = ctypes.sizeof(Desc)
            desc.type = 1  # SDL_JOYSTICK_TYPE_GAMEPAD
            desc.naxes = 6
            desc.nbuttons = 12
            desc.nhats = 1
            desc.name = b"DragonRise Inc. Generic USB Joystick"
            jid = sdl.SDL_AttachVirtualJoystick(ctypes.byref(desc))
            self.assertNotEqual(jid, 0, "could not attach virtual joystick")
            buf = ctypes.create_string_buffer(64)
            sdl.SDL_GUIDToString(sdl.SDL_GetJoystickGUIDForID(jid), buf, 64)
            virtual_guid = buf.value.decode()
            result = sdl.SDL_AddGamepadMapping(f"{virtual_guid},{body}".encode())
            self.assertGreaterEqual(result, 0, "controllerdb mapping rejected by SDL3")
            sdl.SDL_UpdateJoysticks()
            js = sdl.SDL_OpenJoystick(jid)
            gp = sdl.SDL_OpenGamepad(jid)
            self.assertTrue(js and gp, "virtual joystick was not recognized as a gamepad")

            def reset() -> None:
                for axis in range(6):
                    sdl.SDL_SetJoystickVirtualAxis(js, axis, 0)
                for button in range(12):
                    sdl.SDL_SetJoystickVirtualButton(js, button, False)
                sdl.SDL_SetJoystickVirtualHat(js, 0, 0)
                sdl.SDL_UpdateJoysticks()

            def buttons() -> list[int]:
                return [b for b in range(15) if sdl.SDL_GetGamepadButton(gp, b)]

            def axes() -> list[int]:
                return [sdl.SDL_GetGamepadAxis(gp, a) for a in range(6)]

            expected_buttons = {
                0: 3,  # Y
                1: 1,  # B
                2: 0,  # A
                3: 2,  # X
                4: 9,  # left shoulder
                5: 10,  # right shoulder
                8: 4,  # back
                9: 6,  # start
                10: 7,  # left stick click
                11: 8,  # right stick click
            }
            for raw, expected in expected_buttons.items():
                reset()
                sdl.SDL_SetJoystickVirtualButton(js, raw, True)
                sdl.SDL_UpdateJoysticks()
                self.assertEqual(buttons(), [expected], f"raw button b{raw}")
                self.assertNotIn(5, buttons(), "guide/screenshot button must stay unmapped")

            for raw, gpad_axis in ((6, 4), (7, 5)):
                reset()
                sdl.SDL_SetJoystickVirtualButton(js, raw, True)
                sdl.SDL_UpdateJoysticks()
                self.assertGreater(axes()[gpad_axis], 30000, f"raw button b{raw} trigger")

            reset()
            sdl.SDL_SetJoystickVirtualAxis(js, 0, -32768)
            sdl.SDL_UpdateJoysticks()
            self.assertLess(axes()[0], -30000, "left X should be normal")
            reset()
            sdl.SDL_SetJoystickVirtualAxis(js, 0, 32767)
            sdl.SDL_UpdateJoysticks()
            self.assertGreater(axes()[0], 30000, "left X should be normal")
            reset()
            sdl.SDL_SetJoystickVirtualAxis(js, 1, -32768)
            sdl.SDL_UpdateJoysticks()
            self.assertLess(axes()[1], -30000, "left Y should be normal")
            reset()
            sdl.SDL_SetJoystickVirtualAxis(js, 1, 32767)
            sdl.SDL_UpdateJoysticks()
            self.assertGreater(axes()[1], 30000, "left Y should be normal")

            hat_expected = {1: 11, 2: 14, 4: 12, 8: 13}
            for raw_hat, expected in hat_expected.items():
                reset()
                sdl.SDL_SetJoystickVirtualHat(js, 0, raw_hat)
                sdl.SDL_UpdateJoysticks()
                self.assertEqual(buttons(), [expected], f"hat {raw_hat}")
        finally:
            if gp:
                sdl.SDL_CloseGamepad(gp)
            if js:
                sdl.SDL_CloseJoystick(js)
            if jid:
                sdl.SDL_DetachVirtualJoystick(jid)
            sdl.SDL_Quit()


class SessionTests(unittest.TestCase):
    def test_x11(self) -> None:
        session = detect_display_session({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"})
        self.assertEqual(session.kind, "x11")
        self.assertTrue(session.ok)

    def test_wayland_with_xwayland(self) -> None:
        session = detect_display_session(
            {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":1"}
        )
        self.assertEqual(session.kind, "wayland-xwayland")
        self.assertTrue(session.ok)

    def test_wayland_without_xwayland(self) -> None:
        session = detect_display_session(
            {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}
        )
        self.assertEqual(session.kind, "wayland-no-xwayland")
        self.assertFalse(session.ok)

    def test_x11_without_display(self) -> None:
        session = detect_display_session({"XDG_SESSION_TYPE": "x11"})
        self.assertEqual(session.kind, "x11-no-display")
        self.assertFalse(session.ok)

    def test_no_display(self) -> None:
        session = detect_display_session({})
        self.assertEqual(session.kind, "none")
        self.assertFalse(session.ok)


class TargetTests(unittest.TestCase):
    def test_saved_target_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "target.json"
            with mock.patch("mcsplit_core.targets.STATE_FILE", state):
                target = Target("tlauncher", path="/tmp/.minecraft", launcher_cmd="tlauncher", jinput=True)
                save_target(target)
                self.assertEqual(load_saved_target(), target)

    def test_desktop_entry_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            apps = home / "data" / "applications"
            apps.mkdir(parents=True)
            (apps / "tlauncher.desktop").write_text(
                "[Desktop Entry]\nName=TLauncher\nExec=/opt/tlauncher/run --flag %U\n",
                encoding="utf-8",
            )
            env = {"HOME": str(home), "XDG_DATA_HOME": str(home / "data"), "PATH": str(home / "empty")}
            with mock.patch.dict(os.environ, env, clear=False):
                command = find_tlauncher_command()
            self.assertEqual(command, ["/opt/tlauncher/run", "--flag"])

    def test_explicit_launcher_command(self) -> None:
        self.assertEqual(
            find_tlauncher_command('"/opt/My Launcher/tlauncher" --fast'),
            ["/opt/My Launcher/tlauncher", "--fast"],
        )

    def test_forge_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            self.assertFalse(has_forge_1122(game))
            (game / "versions" / "1.12.2-forge-14.23.5.2859").mkdir(parents=True)
            self.assertTrue(has_forge_1122(game))

    def test_forge_detection_libraries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / "libraries" / "net" / "minecraftforge" / "forge" / "1.12.2-14.23.5.2864").mkdir(parents=True)
            self.assertTrue(has_forge_1122(game))


class LaunchTests(unittest.TestCase):
    def test_tlauncher_launch_injects_sdl_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            target = Target("tlauncher", path=str(game))
            env = {"PATH": "/usr/bin"}
            with (
                mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=["/bin/fake-tl"]),
                mock.patch("mcsplit_core.launch.os.execvpe") as exec_mock,
                mock.patch.dict(os.environ, env, clear=True),
            ):
                launch_target(target)
            exec_mock.assert_called_once()
            argv, child_env = exec_mock.call_args.args[1], exec_mock.call_args.args[2]
            self.assertEqual(argv, ["/bin/fake-tl"])
            self.assertEqual(child_env["SDL_GAMECONTROLLERCONFIG"], sdl_config())

    def test_jinput_removes_sdl_mapping(self) -> None:
        target = Target("tlauncher", path="/tmp/.minecraft", jinput=True)
        env = build_launch_env(target, {"SDL_GAMECONTROLLERCONFIG": "old", "KEEP": "1"})
        self.assertNotIn("SDL_GAMECONTROLLERCONFIG", env)
        self.assertEqual(env["KEEP"], "1")


class DuoTests(unittest.TestCase):
    def test_instance_names(self) -> None:
        self.assertEqual(
            duo_instance_names("Base"),
            ("Base", "Base P2"),
        )

    def test_launch_commands_offline_and_online(self) -> None:
        offline = duo_launch_commands(
            ["prismlauncher"], "Base", ("Alice", "Bob")
        )
        self.assertEqual(
            offline,
            [
                ["prismlauncher", "--launch", "Base", "--server", "127.0.0.1", "--offline", "Alice"],
                ["prismlauncher", "--launch", "Base P2", "--server", "127.0.0.1", "--offline", "Bob"],
            ],
        )
        online = duo_launch_commands(["prismlauncher"], "Base", None)
        self.assertEqual(
            online,
            [
                ["prismlauncher", "--launch", "Base", "--server", "127.0.0.1"],
                ["prismlauncher", "--launch", "Base P2", "--server", "127.0.0.1"],
            ],
        )

    def test_duo_mods_excludes_splitscreen_and_bridge(self) -> None:
        names = {mod["name"] for mod in duo_mods()}
        self.assertIn("Legacy4J", names)
        self.assertNotIn("Splitscreen Co-op", names)
        self.assertNotIn("Legacy Splitscreen Bridge", names)

    def test_legacy4j_jar_has_background_input_and_pad_mapping(self) -> None:
        jar = Path(__file__).resolve().parent.parent / "patches" / "Legacy4J-0.1.0+mc1.12.2-srg.jar"
        self.assertTrue(jar.is_file())
        import zipfile

        with zipfile.ZipFile(jar) as archive:
            data = archive.read("assets/legacy/gamecontrollerdb.txt").decode("utf-8")
            self.assertIn("DragonRise Inc. Generic USB Joystick", data)
            self.assertIn("leftx:a0,lefty:a1", data)
            cls = archive.read("wily/legacy/client/control/ControllerManager.class")
            self.assertIn(b"legacy.backgroundControllerInput", cls)
            self.assertIn(b"selectedControllerName", cls)


if __name__ == "__main__":
    unittest.main()
