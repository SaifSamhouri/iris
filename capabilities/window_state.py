"""
Window state — frontmost window metadata and multi-monitor awareness.

Provides:
  - get_all_monitors()        — list all displays with bounds and scale factor
  - get_monitor_for_point(x, y) — which monitor contains a given screen point
  - get_frontmost_window()    — position/size of the focused window
  - get_window_list()         — all visible on-screen windows
"""

import logging
import subprocess
from typing import Dict, List, Optional

logger = logging.getLogger("iris.window_state")

try:
    import Quartz
    import AppKit
    _QUARTZ_AVAILABLE = True
except ImportError:
    _QUARTZ_AVAILABLE = False
    logger.debug("Quartz/AppKit not available; window state uses AppleScript fallback")


# ── Monitor inventory ─────────────────────────────────────────────────────────

def get_all_monitors() -> List[Dict]:
    """
    Return all connected displays with their bounds.

    Each entry: {id, x, y, width, height, is_primary, scale_factor}
    Coordinates are in logical points (AppKit screen space, origin at bottom-left).
    """
    monitors: List[Dict] = []
    if not _QUARTZ_AVAILABLE:
        return monitors
    try:
        screens = AppKit.NSScreen.screens()
        primary = AppKit.NSScreen.mainScreen()
        pf = primary.frame()

        for idx, screen in enumerate(screens):
            f = screen.frame()
            is_primary = (
                abs(f.origin.x - pf.origin.x) < 1 and
                abs(f.origin.y - pf.origin.y) < 1
            )
            monitors.append({
                "id": idx,
                "x": int(f.origin.x),
                "y": int(f.origin.y),
                "width": int(f.size.width),
                "height": int(f.size.height),
                "is_primary": is_primary,
                "scale_factor": float(screen.backingScaleFactor()),
            })
    except Exception as exc:
        logger.warning("get_all_monitors error: %s", exc)
    return monitors


def get_monitor_for_point(x: int, y: int) -> Optional[Dict]:
    """Return the monitor containing (x, y), or None."""
    for m in get_all_monitors():
        if m["x"] <= x < m["x"] + m["width"] and m["y"] <= y < m["y"] + m["height"]:
            return m
    return None


# ── Window list ───────────────────────────────────────────────────────────────

def _window_list_quartz() -> List[Dict]:
    """Return on-screen windows via Quartz CGWindowList."""
    windows: List[Dict] = []
    try:
        raw = Quartz.CGWindowListCopyWindowInfo(
            Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
            Quartz.kCGNullWindowID,
        )
        for win in raw:
            layer = win.get("kCGWindowLayer", 999)
            if layer > 5:
                continue
            bounds = win.get("kCGWindowBounds", {})
            w = int(bounds.get("Width", 0))
            h = int(bounds.get("Height", 0))
            if w < 50 or h < 50:
                continue
            cx, cy = int(bounds.get("X", 0)) + w // 2, int(bounds.get("Y", 0)) + h // 2
            monitor = get_monitor_for_point(cx, cy)
            windows.append({
                "app": win.get("kCGWindowOwnerName", ""),
                "title": win.get("kCGWindowName", ""),
                "x": int(bounds.get("X", 0)),
                "y": int(bounds.get("Y", 0)),
                "width": w,
                "height": h,
                "layer": layer,
                "monitor_id": monitor["id"] if monitor else 0,
            })
    except Exception as exc:
        logger.warning("_window_list_quartz error: %s", exc)
    return windows


def get_window_list() -> List[Dict]:
    """
    Return all visible on-screen windows with metadata.
    Each entry: {app, title, x, y, width, height, layer, monitor_id}
    """
    if _QUARTZ_AVAILABLE:
        return _window_list_quartz()
    return []


# ── Frontmost window ──────────────────────────────────────────────────────────

def _frontmost_applescript() -> Optional[Dict]:
    """AppleScript fallback for frontmost window bounds."""
    script = '''
tell application "System Events"
    set fp to first application process whose frontmost is true
    set appName to name of fp
    try
        set winPos to position of window 1 of fp
        set winSize to size of window 1 of fp
        return appName & "|" & (item 1 of winPos as string) & "|" & ¬
               (item 2 of winPos as string) & "|" & ¬
               (item 1 of winSize as string) & "|" & ¬
               (item 2 of winSize as string)
    on error
        return appName & "|0|0|0|0"
    end try
end tell'''
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            parts = r.stdout.strip().split("|")
            if len(parts) >= 5:
                return {
                    "app": parts[0],
                    "title": "",
                    "x": int(float(parts[1])),
                    "y": int(float(parts[2])),
                    "width": int(float(parts[3])),
                    "height": int(float(parts[4])),
                    "monitor_id": 0,
                }
    except Exception as exc:
        logger.warning("_frontmost_applescript error: %s", exc)
    return None


def get_frontmost_window() -> Optional[Dict]:
    """
    Return metadata for the frontmost (focused) window.

    Returns: {app, title, x, y, width, height, monitor_id}
    or None if unavailable.
    """
    if not _QUARTZ_AVAILABLE:
        return _frontmost_applescript()
    try:
        windows = _window_list_quartz()
        # The first layer-0 window in CGWindowList is the frontmost
        for win in windows:
            if win["layer"] == 0 and win["width"] > 50:
                return win
    except Exception as exc:
        logger.warning("get_frontmost_window error: %s", exc)
    return _frontmost_applescript()


def frontmost_window_summary() -> str:
    """Human-readable one-line summary of the frontmost window, for LLM context."""
    win = get_frontmost_window()
    if not win:
        return "Frontmost window: unknown"
    monitors = get_all_monitors()
    monitor_str = ""
    if monitors and win.get("monitor_id") is not None:
        mid = win["monitor_id"]
        if 0 <= mid < len(monitors):
            m = monitors[mid]
            monitor_str = f", monitor {mid} ({m['width']}×{m['height']})"
    return (
        f"Frontmost window: {win['app']}"
        + (f" — {win['title']}" if win.get("title") else "")
        + f" at ({win['x']}, {win['y']}) size {win['width']}×{win['height']}{monitor_str}"
    )
