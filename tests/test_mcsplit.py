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
from mcsplit_core.device_config import (
    assignment_errors,
    default_assignments,
    parse_device_config,
    read_device_config,
    render_device_config,
    write_device_config,
)
from mcsplit_core.duo import (
    RETIRED_SPLIT_NAME,
    install_duo_launcher,
    launch_duo,
    migrate_server_world,
    retire_legacy_split,
    setup_duo,
    unretire_legacy_split,
)
from mcsplit_core.layout import place_window
from mcsplit_core.install import duo_mods, install_split_prism
from mcsplit_core.install import (
    SPLIT_CONFIG_PROPERTIES,
    SPLIT_SCREEN_CONFIG,
    cfg_quote,
    has_forge_1122,
    parse_env_value,
    update_cfg_settings,
)
from mcsplit_core.launch import (
    build_launch_env,
    detect_launcher,
    launch_target,
    require_prism_launcher,
)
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

    def test_detect_launcher_prefers_prism_then_tlauncher(self) -> None:
        with (
            mock.patch("mcsplit_core.launch.find_prism_launcher", return_value=["prism"]),
            mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=["tl"]),
        ):
            self.assertEqual(detect_launcher(), "PrismLauncher")
        with (
            mock.patch("mcsplit_core.launch.find_prism_launcher", return_value=None),
            mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=["tl"]),
        ):
            self.assertEqual(detect_launcher(), "TLauncher")
        with (
            mock.patch("mcsplit_core.launch.find_prism_launcher", return_value=None),
            mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=None),
        ):
            self.assertIsNone(detect_launcher())

    def test_require_prism_launcher_reports_missing_launchers(self) -> None:
        with (
            mock.patch("mcsplit_core.launch.find_prism_launcher", return_value=None),
            mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=None),
        ):
            with self.assertRaisesRegex(RuntimeError, "PrismLauncher or TLauncher"):
                require_prism_launcher()
        with (
            mock.patch("mcsplit_core.launch.find_prism_launcher", return_value=None),
            mock.patch("mcsplit_core.launch.find_tlauncher_command", return_value=["tl"]),
        ):
            with self.assertRaisesRegex(RuntimeError, "TLauncher.*PrismLauncher"):
                require_prism_launcher()

    def test_jinput_removes_sdl_mapping(self) -> None:
        target = Target("tlauncher", path="/tmp/.minecraft", jinput=True)
        env = build_launch_env(target, {"SDL_GAMECONTROLLERCONFIG": "old", "KEEP": "1"})
        self.assertNotIn("SDL_GAMECONTROLLERCONFIG", env)
        self.assertEqual(env["KEEP"], "1")


class DuoTests(unittest.TestCase):
    def test_split_mods_include_splitscreen_and_bridge(self) -> None:
        names = {mod["name"] for mod in duo_mods()}
        self.assertIn("Legacy4J", names)
        self.assertIn("Splitscreen Co-op", names)
        self.assertIn("Legacy Splitscreen Bridge", names)

    def test_split_presets_keep_legacy_controller_bridge_config(self) -> None:
        self.assertEqual(SPLIT_CONFIG_PROPERTIES["controllerSupport"], "false")
        self.assertEqual(SPLIT_CONFIG_PROPERTIES["selectedControllerName"], "PS3")
        self.assertEqual(SPLIT_SCREEN_CONFIG["player1Controller"], "true")
        self.assertEqual(SPLIT_SCREEN_CONFIG["splitDirection"], "HORIZONTAL")
        self.assertEqual(SPLIT_SCREEN_CONFIG["player1.controller"], "auto")

    def test_install_split_prism_merges_split_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp) / "instance" / "minecraft"
            game.mkdir(parents=True)
            with mock.patch("mcsplit_core.install.install_prism", return_value=game):
                result = install_split_prism("Base")
            self.assertEqual(result, game)
            props = (game / "config" / "legacy4j.properties").read_text(encoding="utf-8")
            split = (game / "config" / "splitscreen-client.cfg").read_text(encoding="utf-8")
            self.assertIn("controllerSupport=false", props)
            self.assertIn("selectedControllerName=PS3", props)
            self.assertIn("player1Controller=true", split)
            self.assertIn("splitDirection=HORIZONTAL", split)
            device_file = game / "config" / "mcsplit-devices.properties"
            self.assertTrue(device_file.is_file())
            screens, _aliases = parse_device_config(device_file.read_text(encoding="utf-8"))
            self.assertTrue(
                screens["screen1"] == "keyboard"
                or screens["screen1"].startswith("controller:")
            )
            self.assertIn("screen2", screens)

    def test_device_config_defaults_and_validation(self) -> None:
        ps3 = {
            "guid": "030000004c0500006802000011810000",
            "name": "Sony PLAYSTATION(R)3 Controller",
            "sdl_name": "PS3 Controller",
        }
        dragon = {
            "guid": "03000000790000000600000010010000",
            "name": "DragonRise Inc. Generic USB Joystick",
            "sdl_name": "DragonRise Inc. Generic USB Joystick",
        }
        assignments = default_assignments([dragon, ps3])
        self.assertEqual(assignments["screen1"], f"controller:{ps3['guid']}")
        self.assertEqual(assignments["screen2"], f"controller:{dragon['guid']}")
        one = default_assignments([ps3])
        self.assertEqual(one["screen1"], f"controller:{ps3['guid']}")
        self.assertEqual(one["screen2"], "keyboard")
        none = default_assignments([])
        self.assertEqual(none, {"screen1": "keyboard", "screen2": "none"})
        self.assertTrue(assignment_errors({"screen1": "keyboard", "screen2": "keyboard"}, []))
        self.assertTrue(
            assignment_errors(
                {
                    "screen1": f"controller:{ps3['guid']}",
                    "screen2": f"controller:{ps3['guid']}",
                },
                [ps3],
            )
        )
        text = render_device_config({"screen1": "keyboard", "screen2": "none"}, [ps3])
        screens, aliases = parse_device_config(text)
        self.assertEqual(screens["screen1"], "keyboard")
        self.assertEqual(aliases[ps3["guid"]], "PS3 Controller")

    def test_device_config_accepts_four_controllers(self) -> None:
        pads = [
            {
                "guid": f"{index:032x}",
                "name": f"Pad {index}",
                "sdl_name": f"Pad {index}",
            }
            for index in range(1, 5)
        ]
        assignments = {
            f"screen{index}": f"controller:{pads[index - 1]['guid']}"
            for index in range(1, 5)
        }
        self.assertEqual(assignment_errors(assignments, pads), [])
        duplicate = dict(assignments)
        duplicate["screen4"] = f"controller:{pads[0]['guid']}"
        self.assertTrue(assignment_errors(duplicate, pads))
        duplicate_keyboard = dict(assignments)
        duplicate_keyboard["screen3"] = "keyboard"
        duplicate_keyboard["screen1"] = "keyboard"
        self.assertTrue(assignment_errors(duplicate_keyboard, pads))

    def test_write_device_config_preserves_screen_choices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = Path(tmp)
            config = game / "config"
            config.mkdir()
            path = config / "mcsplit-devices.properties"
            path.write_text("screen1=keyboard\nscreen2=none\n", encoding="utf-8")
            screens = write_device_config(game, [])
            self.assertEqual(screens["screen1"], "keyboard")
            self.assertEqual(screens["screen2"], "none")
            read_screens, _aliases = read_device_config(game)
            self.assertEqual(read_screens["screen1"], "keyboard")

    def test_unretire_and_retire_legacy_split_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "PrismLauncher"
            main = base / "instances" / "Legacy Split 1.12.2"
            retired = base / "instances" / RETIRED_SPLIT_NAME
            retired.mkdir(parents=True)
            (retired / ".mcsplit-instance").write_text("managed\n", encoding="utf-8")
            (retired / "instance.cfg").write_text(
                f"[General]\nname={RETIRED_SPLIT_NAME}\n", encoding="utf-8"
            )

            def lookup(name: str):
                for path in (main, retired):
                    if path.name == name and path.is_dir():
                        return path
                return None

            with mock.patch("mcsplit_core.duo.prism_instance_dir", side_effect=lookup):
                unretire_legacy_split()
                self.assertTrue(main.is_dir())
                self.assertFalse(retired.is_dir())
                self.assertIn(
                    "name=Legacy Split 1.12.2",
                    (main / "instance.cfg").read_text(encoding="utf-8"),
                )
                retire_legacy_split()
                self.assertTrue(retired.is_dir())
                self.assertIn(
                    f"name={RETIRED_SPLIT_NAME}",
                    (retired / "instance.cfg").read_text(encoding="utf-8"),
                )

    def test_migrate_server_world_maps_player_data(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            server = root / "server"
            world = server / "world"
            (world / "playerdata").mkdir(parents=True)
            (world / "level.dat").write_bytes(b"level")
            (world / "playerdata" / "p1uid.dat").write_bytes(b"player1")
            (world / "playerdata" / "p2uid.dat").write_bytes(b"player2")
            (server / "usercache.json").write_text(
                json.dumps([
                    {"name": "Player1", "uuid": "p1uid"},
                    {"name": "Player2", "uuid": "p2uid"},
                ]),
                encoding="utf-8",
            )
            instance = root / "instance"
            game = instance / "minecraft"
            (game / "config").mkdir(parents=True)
            (game / "config" / "splitscreen-characters.properties").write_text(
                "characters=tico\n", encoding="utf-8"
            )
            (game / "usercache.json").write_text(
                json.dumps([
                    {"name": "reverzee", "uuid": "hostuid"},
                    {"name": "tico", "uuid": "ticouid"},
                ]),
                encoding="utf-8",
            )
            with (
                mock.patch("mcsplit_core.duo.DUO_SERVER_DIR", server),
                mock.patch("mcsplit_core.duo.prism_instance_dir", return_value=instance),
            ):
                migrate_server_world("Base")
            dest = game / "saves" / "Duo World"
            self.assertEqual((dest / "level.dat").read_bytes(), b"level")
            self.assertEqual((dest / "playerdata" / "hostuid.dat").read_bytes(), b"player1")
            self.assertEqual((dest / "playerdata" / "ticouid.dat").read_bytes(), b"player2")

    def test_launch_duo_execs_single_normal_prism_instance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            instance = Path(tmp) / "instance"
            with (
                mock.patch("mcsplit_core.duo.setup_duo") as setup_mock,
                mock.patch("mcsplit_core.duo.unretire_legacy_split"),
                mock.patch("mcsplit_core.duo.prism_instance_dir", return_value=instance),
                mock.patch("mcsplit_core.duo._client_pids", return_value=[]),
                mock.patch("mcsplit_core.duo.require_prism_launcher", return_value=["prism"]),
                mock.patch("mcsplit_core.duo.os.execvpe") as exec_mock,
            ):
                launch_duo("Base")
        setup_mock.assert_called_once_with("Base", no_bootstrap=False)
        exec_mock.assert_called_once()
        args = exec_mock.call_args
        self.assertEqual(args.args[0], "prism")
        self.assertEqual(args.args[1], ["prism", "--launch", "Base"])
        self.assertEqual(args.args[2], os.environ)

    def test_launch_duo_skips_when_client_already_running(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            instance = Path(tmp) / "instance"
            with (
                mock.patch("mcsplit_core.duo.setup_duo"),
                mock.patch("mcsplit_core.duo.unretire_legacy_split"),
                mock.patch("mcsplit_core.duo.prism_instance_dir", return_value=instance),
                mock.patch("mcsplit_core.duo._client_pids", return_value=[123]),
                mock.patch("mcsplit_core.duo.require_prism_launcher") as launcher_mock,
                mock.patch("mcsplit_core.duo.os.execvpe") as exec_mock,
            ):
                launch_duo("Base")
        launcher_mock.assert_not_called()
        exec_mock.assert_not_called()

    def test_place_window_splits_monitor_into_equal_bands(self) -> None:
        outputs = [
            {
                "name": "DP-1",
                "primary": True,
                "rect": {"x": 0, "y": 0, "width": 1920, "height": 1080},
            }
        ]
        with mock.patch("mcsplit_core.layout.i3_command", return_value=True) as command:
            self.assertTrue(place_window(42, 1, outputs, None, 3))
        sent = [call.args[0] for call in command.call_args_list]
        self.assertIn('[id="42"] resize set 1920 360', sent)
        self.assertIn('[id="42"] move position 0 360', sent)

    def test_install_duo_launcher_is_single_entry_point(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            data = Path(tmp) / "data"
            with mock.patch.dict(os.environ, {"HOME": str(home), "XDG_DATA_HOME": str(data)}):
                desktop = install_duo_launcher()
            wrapper = home / ".local" / "bin" / "minecraft-duo"
            self.assertTrue(wrapper.is_file())
            self.assertTrue(os.access(wrapper, os.X_OK))
            script = wrapper.read_text(encoding="utf-8")
            self.assertIn("./mcsplit.py launch", script)
            self.assertIn("duo-launch.log", script)
            self.assertIn("notify-send", script)
            self.assertIn("status=$?", script)
            entry = desktop.read_text(encoding="utf-8")
            self.assertIn("Name=Minecraft Duo", entry)
            self.assertIn(f"Exec={wrapper}", entry)
            self.assertIn("Terminal=false", entry)

    def test_legacy4j_jar_has_per_player_context_and_pad_mapping(self) -> None:
        root = Path(__file__).resolve().parent.parent
        jar = root / "patches" / "Legacy4J-0.1.0+mc1.12.2-srg.jar"
        self.assertTrue(jar.is_file())
        import zipfile

        with zipfile.ZipFile(jar) as archive:
            data = archive.read("assets/legacy/gamecontrollerdb.txt").decode("utf-8")
            self.assertIn("DragonRise Inc. Generic USB Joystick", data)
            self.assertIn("leftx:a0,lefty:a1", data)
            cls = archive.read("wily/legacy/client/control/ControllerManager.class")
            self.assertIn(b"legacy.backgroundControllerInput", cls)
            self.assertIn(b"selectedControllerName", cls)
            self.assertIn(b"updateSplitForPlayer", cls)
            self.assertIn(b"suppressStartUntilRelease", cls)
            self.assertIn(b"isGameplayKeyDown", cls)
            self.assertIn(b"releaseGameplayKeys", cls)
            self.assertIn(b"usesExternalMovement", cls)
        bridge = root / "bridge" / "dist" / "legacysplitbridge-0.1.0.jar"
        self.assertTrue(bridge.is_file())
        with zipfile.ZipFile(bridge) as archive:
            cls = archive.read("dev/mcsplit/bridge/BridgeController.class")
            self.assertIn(b"updateForContext", cls)
            self.assertIn(b"tickJoin", cls)
            self.assertIn(b"isKeyboardBlocked", cls)
            self.assertIn(b"isMouseBlocked", cls)
            self.assertNotIn(b"snapshotBean", cls)
            self.assertNotIn(b"PlayerState", cls)
            names = set(archive.namelist())
            self.assertIn("dev/mcsplit/bridge/DeviceAssignments.class", names)
            for cls_name in (
                "KeyBindingMixin",
                "MovementInputFromOptionsMixin",
                "MinecraftInputMixin",
                "GuiScreenKeyboardMixin",
                "MouseHelperMixin",
                "MouseHelperAccessor",
                "EntityRendererMixin",
            ):
                self.assertIn(f"dev/mcsplit/bridge/mixin/{cls_name}.class", names)


if __name__ == "__main__":
    unittest.main()
