#!/usr/bin/env python3
"""Legacy4J + Splitscreen Co-op toolkit for Minecraft 1.12.2.

Commands:
  setup           One-step install: bootstrap, install, diagnose, remember target.
  install         Install into PrismLauncher, TLauncher or a Forge game directory.
  doctor          Check display session, Java 8, controllers, mods and logs.
  launch          Launch PrismLauncher or TLauncher with SDL mappings applied.
  map-controller  Interactive SDL3 mapping wizard for a connected controller.
  bootstrap       Download and verify the pinned jars into work/mods/.
  duo             Install/launch two separate instances, one per controller.
"""

from __future__ import annotations

import argparse
import sys

from mcsplit_core.config import (
    DEFAULT_DUO_BASE,
    DEFAULT_PRISM_NAME,
    DUO_CONTROLLER_NAMES,
    DUO_OFFLINE_NAMES,
    DUO_P2_SUFFIX,
)
from mcsplit_core.controllers import check_mappings, map_controller
from mcsplit_core.doctor import doctor
from mcsplit_core.controller_test import run_controller_test
from mcsplit_core.duo import doctor_duo, launch_duo, setup_duo
from mcsplit_core.duo_server import install_server, start_server, stop_server
from mcsplit_core.layout import set_bar_mode
from mcsplit_core.launch import launch_target
from mcsplit_core.targets import (
    resolve_install_target,
    resolve_target,
    save_target,
)
from mcsplit_core.util import bootstrap
from mcsplit_core.workflow import install_target, setup_target


def _add_target_args(parser: argparse.ArgumentParser, include_dir: bool = True) -> None:
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--prism",
        nargs="?",
        const=DEFAULT_PRISM_NAME,
        metavar="NAME",
        help=f"use a Prism instance (default: {DEFAULT_PRISM_NAME!r})",
    )
    group.add_argument(
        "--tlauncher",
        nargs="?",
        const="",
        metavar="GAME_DIR",
        help="use TLauncher's game directory (default: ~/.minecraft)",
    )
    if include_dir:
        group.add_argument(
            "--dir",
            metavar="GAME_DIR",
            help="use an existing Forge 1.12.2 game directory",
        )


def _add_install_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--force",
        action="store_true",
        help="adopt/overwrite an existing Prism instance",
    )
    parser.add_argument(
        "--no-bootstrap",
        action="store_true",
        help="skip downloading/verifying jars first",
    )
    parser.add_argument(
        "--jinput",
        action="store_true",
        help="use Splitscreen Co-op's old JInput backend instead of SDL "
        "(not real gamepad support)",
    )
    parser.add_argument(
        "--launcher-cmd",
        metavar="CMD",
        help="override the TLauncher command (saved for launch)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("bootstrap", help="download and verify pinned jars into work/mods")

    setup = sub.add_parser(
        "setup",
        help="one-step install: bootstrap, install, diagnose, remember target",
    )
    _add_target_args(setup)
    _add_install_options(setup)
    setup.add_argument(
        "--launch",
        action="store_true",
        help="launch after installation and diagnostics pass",
    )

    install = sub.add_parser("install", help="install mods and config")
    _add_target_args(install)
    _add_install_options(install)

    doc = sub.add_parser("doctor", help="check environment and installation")
    _add_target_args(doc)

    run = sub.add_parser("launch", help="launch PrismLauncher or TLauncher")
    _add_target_args(run, include_dir=False)
    run.add_argument(
        "--launcher-cmd",
        metavar="CMD",
        help="override the TLauncher command",
    )

    duo = sub.add_parser(
        "duo",
        help="two separate instances, one Legacy4J-only instance per controller",
    )
    duo_sub = duo.add_subparsers(dest="duo_command", required=True)
    duo_setup = duo_sub.add_parser("setup", help="install/update both duo Prism instances")
    duo_setup.add_argument(
        "--base",
        default=DEFAULT_DUO_BASE,
        metavar="NAME",
        help=f"base instance name; second is '<NAME>{DUO_P2_SUFFIX}' (default: {DEFAULT_DUO_BASE!r})",
    )
    duo_setup.add_argument(
        "--p1-controller",
        default=DUO_CONTROLLER_NAMES[0],
        metavar="NAME",
        help=f"controller name substring for Player 1 (default: {DUO_CONTROLLER_NAMES[0]!r})",
    )
    duo_setup.add_argument(
        "--p2-controller",
        default=DUO_CONTROLLER_NAMES[1],
        metavar="NAME",
        help=f"controller name substring for Player 2 (default: {DUO_CONTROLLER_NAMES[1]!r})",
    )
    duo_setup.add_argument("--force", action="store_true", help="adopt/overwrite existing instances")
    duo_setup.add_argument("--no-bootstrap", action="store_true", help="skip cached jar verification")
    duo_launch = duo_sub.add_parser("launch", help="launch both duo instances")
    duo_launch.add_argument("--base", default=DEFAULT_DUO_BASE, metavar="NAME")
    duo_launch.add_argument(
        "--online",
        action="store_true",
        help="use the active Prism account instead of distinct offline names",
    )
    duo_launch.add_argument(
        "--names",
        metavar="N1,N2",
        help=f"offline player names (default: {','.join(DUO_OFFLINE_NAMES)})",
    )
    duo_launch.add_argument(
        "--output",
        metavar="NAME",
        help="i3 output/monitor for both windows (default: primary)",
    )
    duo_doctor = duo_sub.add_parser("doctor", help="check both duo instances")
    duo_doctor.add_argument("--base", default=DEFAULT_DUO_BASE, metavar="NAME")
    duo_test = duo_sub.add_parser(
        "test-controller",
        help="read raw evdev axes to calibrate a controller mapping",
    )
    duo_test.add_argument("--name", default="DragonRise", metavar="NAME")
    duo_test.add_argument("--seconds", type=float, default=30.0, metavar="N")
    duo_sub.add_parser("server", help="install/start the single shared local server")
    duo_sub.add_parser("stop", help="stop the shared local server")

    mapper = sub.add_parser(
        "map-controller",
        help="interactive SDL mapping wizard for a connected controller",
    )
    mapper.add_argument("--check", action="store_true", help="validate controllerdb.txt and exit")
    mapper.add_argument("--guid", help="override the SDL GUID (32 hex chars)")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "bootstrap":
            bootstrap()
        elif args.command == "setup":
            target = resolve_install_target(args.prism, args.tlauncher, args.dir)
            code = setup_target(
                target,
                force=args.force,
                use_jinput=args.jinput,
                no_bootstrap=args.no_bootstrap,
                do_launch=args.launch,
                launcher_cmd=args.launcher_cmd,
            )
            sys.exit(code)
        elif args.command == "install":
            target = resolve_install_target(args.prism, args.tlauncher, args.dir)
            if args.launcher_cmd:
                target.launcher_cmd = args.launcher_cmd
            install_target(
                target,
                force=args.force,
                use_jinput=args.jinput,
                no_bootstrap=args.no_bootstrap,
            )
            print(f"saved target: {target.label()}")
        elif args.command == "doctor":
            target = resolve_target(args.prism, args.tlauncher, args.dir)
            sys.exit(1 if doctor(target) else 0)
        elif args.command == "launch":
            target = resolve_target(args.prism, args.tlauncher, None)
            if target is None:
                raise RuntimeError("no saved target; run ./mcsplit.py setup first")
            if target.kind == "dir":
                raise RuntimeError(
                    "generic game directories cannot be auto-launched; use --prism or --tlauncher"
                )
            explicit = args.prism is not None or args.tlauncher is not None
            if args.launcher_cmd:
                target.launcher_cmd = args.launcher_cmd
                explicit = True
            if explicit:
                save_target(target)
            launch_target(target, args.launcher_cmd)
        elif args.command == "duo":
            if args.duo_command == "setup":
                setup_duo(
                    args.base,
                    force=args.force,
                    no_bootstrap=args.no_bootstrap,
                    controller_names=(args.p1_controller, args.p2_controller),
                )
            elif args.duo_command == "launch":
                if args.names:
                    parts = tuple(part.strip() for part in args.names.split(","))
                    if len(parts) != 2 or not all(parts):
                        raise ValueError("--names expects two comma-separated player names")
                    offline_names: tuple[str, str] | None = parts
                elif args.online:
                    offline_names = None
                else:
                    offline_names = DUO_OFFLINE_NAMES
                launch_duo(args.base, offline_names, args.output)
            elif args.duo_command == "doctor":
                sys.exit(1 if doctor_duo(args.base) else 0)
            elif args.duo_command == "test-controller":
                run_controller_test(args.name, args.seconds)
            elif args.duo_command == "server":
                start_server()
            elif args.duo_command == "stop":
                stop_server()
                set_bar_mode("dock")
        elif args.command == "map-controller":
            if args.check:
                sys.exit(1 if check_mappings() else 0)
            map_controller(args.guid)
    except (RuntimeError, OSError, EOFError, KeyboardInterrupt, ValueError) as exc:
        print(f"\nerror: {exc}" if str(exc) else "\naborted", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
