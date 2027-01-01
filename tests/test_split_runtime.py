"""Runtime split-screen test for the Legacy Splitscreen Bridge.

Run directly (needs a graphical session with PrismLauncher):

    python3 tests/test_split_runtime.py

It launches the configured Prism instance into an isolated test world, drives
Player 2 through Splitscreen Co-op's built-in Gamepad.inject() debug flags, and
restores the instance config/log/world afterwards. No physical controller input
is used.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcsplit_core.config import DEFAULT_PRISM_NAME  # noqa: E402
from mcsplit_core.targets import load_saved_target, prism_instance_dir  # noqa: E402

_RUN_RUNTIME = __name__ == "__main__" or os.environ.get("MCSPLIT_RUNTIME") == "1"
TEST_WORLD = "splitscreen-test"
TEST_JVM_ARGS = (
    "-Dsplitscreen.sdl=on -Dsplitscreen.autoJoin=true "
    "-Dsplitscreen.autoWorld=1 -Dmcsplit.testLog=true"
)


def _test_instance() -> tuple[str, Path] | None:
    override = os.environ.get("MCSPLIT_TEST_PRISM_INSTANCE")
    if override:
        name = override
    else:
        target = load_saved_target()
        if target is not None and target.kind == "prism" and target.name:
            name = target.name
        else:
            name = DEFAULT_PRISM_NAME
    instance = prism_instance_dir(name)
    return (name, instance) if instance is not None else None


def _test_java_pids() -> list[int]:
    pids: list[int] = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            raw = Path(f"/proc/{entry}/cmdline").read_bytes()
        except OSError:
            continue
        parts = [part for part in raw.split(b"\0") if part]
        if not parts:
            continue
        exe = parts[0]
        if not (exe.endswith(b"/java") or b"/jre-legacy/bin/java" in raw):
            continue
        if not any(part == b"-Dsplitscreen.autoWorld=1" for part in parts):
            continue
        pids.append(int(entry))
    return pids


def _kill_test_java() -> None:
    pids = _test_java_pids()
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.time() + 2.0
    while time.time() < deadline and _test_java_pids():
        time.sleep(0.1)
    for pid in _test_java_pids():
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    deadline = time.time() + 1.0
    while time.time() < deadline and _test_java_pids():
        time.sleep(0.05)


class SplitRuntimeHarness:
    def __init__(self, instance_name: str, instance: Path) -> None:
        self.instance_name = instance_name
        self.instance = instance
        self.mine = instance / "minecraft"
        self.cfg = instance / "instance.cfg"
        self.log = self.mine / "logs" / "latest.log"
        self.debug = self.mine / "debug"
        self.screenshots = self.mine / "screenshots"
        self.save = self.mine / "saves" / TEST_WORLD
        self.proc: subprocess.Popen[bytes] | None = None
        self.stdout: tempfile._TemporaryFileWrapper[bytes] | None = None
        self.original_cfg = ""
        self.original_log: bytes | None = None
        self.old_screenshots: set[str] = set()

    def start(self) -> None:
        self.original_cfg = self.cfg.read_text(encoding="utf-8")
        lines = []
        for line in self.original_cfg.splitlines():
            if line.startswith("JvmArgs="):
                line = f"JvmArgs={TEST_JVM_ARGS}"
            lines.append(line)
        self.cfg.write_text("\n".join(lines) + "\n", encoding="utf-8")

        shutil.rmtree(self.debug, ignore_errors=True)
        shutil.rmtree(self.save, ignore_errors=True)
        self.old_screenshots = (
            {path.name for path in self.screenshots.glob("*")}
            if self.screenshots.is_dir()
            else set()
        )
        if self.log.is_file():
            self.original_log = self.log.read_bytes()
            self.log.unlink()

        self.stdout = tempfile.TemporaryFile()
        self.proc = subprocess.Popen(
            ["prismlauncher", "--launch", self.instance_name],
            stdout=self.stdout,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        self.wait_for("Player 2 joining", timeout=75)
        self.wait_for("[dev] copy 2 players", timeout=20)
        time.sleep(0.35)

    def read_log(self) -> str:
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def wait_for(self, needle: str, timeout: float) -> str:
        deadline = time.time() + timeout
        while time.time() < deadline:
            text = self.read_log()
            if needle in text:
                return text
            time.sleep(0.15)
        raise AssertionError(
            f"timed out waiting for {needle!r}; log tail:\n" + self.read_log()[-2500:]
        )

    def flag(self, name: str) -> None:
        self.debug.mkdir(parents=True, exist_ok=True)
        (self.debug / name).write_text("x", encoding="utf-8")

    def commands(self, text: str) -> None:
        self.debug.mkdir(parents=True, exist_ok=True)
        (self.debug / "cmds").write_text(text.rstrip() + "\n", encoding="utf-8")
        time.sleep(0.45)

    def press(self, name: str, wait: float = 0.22) -> None:
        self.flag(f"press_{name}")
        time.sleep(wait)

    def status_screen(self, timeout: float = 2.0) -> str:
        before = len(re.findall(r"\[dev\] P1 pos=", self.read_log()))
        self.flag("status")
        deadline = time.time() + timeout
        while time.time() < deadline:
            text = self.read_log()
            lines = [line for line in text.splitlines() if "[dev] P1 pos=" in line]
            if len(lines) > before:
                match = re.search(r"\| P2 world=.*? screen=(\S+)", lines[-1])
                if match:
                    return match.group(1)
            time.sleep(0.08)
        raise AssertionError("no fresh status line; log tail:\n" + self.read_log()[-2000:])

    def screenshot_names(self) -> set[str]:
        if not self.screenshots.is_dir():
            return set()
        return {path.name for path in self.screenshots.glob("*")}

    def close(self) -> None:
        if self.proc is not None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
            except OSError:
                pass
            deadline = time.time() + 3.0
            while time.time() < deadline and self.proc.poll() is None:
                time.sleep(0.1)
            if self.proc.poll() is None:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except OSError:
                    pass
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass
        _kill_test_java()
        time.sleep(0.35)
        if self.stdout is not None:
            self.stdout.close()

        self.cfg.write_text(self.original_cfg, encoding="utf-8")
        shutil.rmtree(self.debug, ignore_errors=True)
        shutil.rmtree(self.save, ignore_errors=True)
        for name in (self.screenshot_names() - self.old_screenshots) | {
            "autoworld-test.png",
            "p1.png",
            "p2.png",
            "composite.png",
        }:
            try:
                (self.screenshots / name).unlink()
            except OSError:
                pass
        if self.original_log is not None:
            self.log.parent.mkdir(parents=True, exist_ok=True)
            self.log.write_bytes(self.original_log)
        elif self.log.exists():
            self.log.unlink()


@unittest.skipUnless(_RUN_RUNTIME, "run directly: python3 tests/test_split_runtime.py")
class SplitRuntimeTests(unittest.TestCase):
    maxDiff = None

    def test_p2_crafting_exit_sprint_and_inventory_dpad(self) -> None:
        if shutil.which("prismlauncher") is None:
            self.skipTest("prismlauncher not installed")
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("no graphical session")
        found = _test_instance()
        if found is None:
            self.skipTest("Prism test instance not found")
        instance_name, instance = found
        h = SplitRuntimeHarness(instance_name, instance)
        h.start()
        try:
            # Place a crafting table in front of P2 and switch both players to survival.
            h.commands(
                "gamemode 0 @a\n"
                "tp Player2 -238 83 135 0 0\n"
                "setblock -238 84 137 crafting_table"
            )

            # P2 opens the crafting table with X and closes it with START.
            h.press("X")
            self.assertEqual(h.status_screen(), "LegacyCraftingScreen")
            h.press("START")
            self.assertEqual(h.status_screen(), "null")

            # Reopen and close with B.
            h.press("X")
            self.assertEqual(h.status_screen(), "LegacyCraftingScreen")
            h.press("B")
            self.assertEqual(h.status_screen(), "null")

            # Sprint (L3) must not trigger a Legacy4J screenshot.
            shots_before = h.screenshot_names()
            log_before = len(h.read_log())
            h.press("L3", 0.4)
            new_log = h.read_log()[log_before:]
            self.assertNotIn("Saved screenshot as", new_log)
            self.assertEqual(h.screenshot_names(), shots_before)

            # P2 opens the survival inventory and walks the cursor with the d-pad.
            h.press("Y")
            self.assertEqual(h.status_screen(), "GuiInventory")
            # B must also leave the vanilla inventory screen.
            h.press("B")
            self.assertEqual(h.status_screen(), "null")
            h.press("Y")
            self.assertEqual(h.status_screen(), "GuiInventory")
            for button in ["UP"] * 5 + ["DOWN"] * 4 + ["RIGHT"] * 3 + ["LEFT"] * 3:
                h.press(button, 0.115)
            time.sleep(0.2)
            self.assertEqual(h.status_screen(), "GuiInventory")

            lines = [
                line
                for line in h.read_log().splitlines()
                if "[bridge-test]" in line and " p=2 screen=GuiInventory " in line
            ]
            self.assertTrue(lines, "no bridge navigation trace recorded")
            prev: tuple[float, float] | None = None
            vertical_moves = 0
            horizontal_moves = 0
            for line in lines:
                match = re.search(
                    r"dpad=(\d{4}) stick=\S+ pt=(-|[\d.]+),(-|[\d.]+)",
                    line,
                )
                if not match:
                    continue
                dpad = match.group(1)
                if match.group(2) == "-" or match.group(3) == "-":
                    continue
                point = (float(match.group(2)), float(match.group(3)))
                if prev is not None and point != prev:
                    dx = point[0] - prev[0]
                    dy = point[1] - prev[1]
                    if dpad in ("1000", "0100"):  # up/down
                        self.assertLessEqual(
                            abs(dx),
                            1.0,
                            f"vertical d-pad jumped diagonally: {prev} -> {point} ({line})",
                        )
                        if abs(dy) > 1.0:
                            vertical_moves += 1
                    elif dpad in ("0010", "0001"):  # left/right
                        self.assertLessEqual(
                            abs(dy),
                            1.0,
                            f"horizontal d-pad jumped diagonally: {prev} -> {point} ({line})",
                        )
                        if abs(dx) > 1.0:
                            horizontal_moves += 1
                prev = point
            self.assertGreaterEqual(vertical_moves, 2, "d-pad up/down did not move vertically")
            self.assertGreaterEqual(horizontal_moves, 2, "d-pad left/right did not move horizontally")
        finally:
            h.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
