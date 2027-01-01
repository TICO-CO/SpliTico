"""Display-server detection for X11 and Wayland/XWayland sessions."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class DisplaySession:
    """Detected login session and whether Minecraft's X11 backend can start."""

    kind: str
    session_type: str
    display: str | None
    wayland_display: str | None

    @property
    def ok(self) -> bool:
        return self.kind in {"x11", "wayland-xwayland"}

    def label(self) -> str:
        if self.kind == "x11":
            return f"X11 (DISPLAY={self.display})"
        if self.kind == "wayland-xwayland":
            return (
                f"Wayland with XWayland (WAYLAND_DISPLAY={self.wayland_display}, "
                f"DISPLAY={self.display})"
            )
        return self.kind


def detect_display_session(environ: Mapping[str, str] | None = None) -> DisplaySession:
    """Detect the session Minecraft 1.12.2 (LWJGL2) will actually run on.

    LWJGL2 only speaks X11, so Wayland sessions must provide XWayland (DISPLAY).
    """
    env = os.environ if environ is None else environ
    session_type = env.get("XDG_SESSION_TYPE", "").strip().lower()
    display = env.get("DISPLAY") or None
    wayland_display = env.get("WAYLAND_DISPLAY") or None

    is_wayland = session_type == "wayland" or (not session_type and bool(wayland_display))
    if is_wayland:
        if display:
            return DisplaySession("wayland-xwayland", session_type, display, wayland_display)
        return DisplaySession("wayland-no-xwayland", session_type, display, wayland_display)
    if display:
        return DisplaySession("x11", session_type or "x11", display, wayland_display)
    if session_type == "x11":
        return DisplaySession("x11-no-display", session_type, display, wayland_display)
    return DisplaySession("none", session_type or "unknown", display, wayland_display)
