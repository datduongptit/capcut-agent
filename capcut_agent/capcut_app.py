"""Control the CapCut desktop app on macOS (no official API exists).

- quit/open: AppleScript. Always quit CapCut before writing a draft: CapCut overwrites drafts it has open.
- export: sends the Export shortcut + Return through System Events. Needs Accessibility permission
  (System Settings ▸ Privacy & Security ▸ Accessibility) for the app that runs this code
  (Terminal, iTerm, or Claude).
"""
from __future__ import annotations

import plistlib
import platform
import subprocess
import time
from pathlib import Path

APP_NAME = "CapCut"


def _mac() -> None:
    if platform.system() != "Darwin":
        raise RuntimeError("CapCut app control only works on macOS.")


def osascript(script: str) -> str:
    _mac()
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        msg = r.stderr.strip()
        if "not allowed" in msg or "1002" in msg or "assistive" in msg:
            msg += ("\n→ Grant Accessibility: System Settings ▸ Privacy & Security ▸ Accessibility, "
                    "turn on Terminal (or the app running this agent), then try again.")
        raise RuntimeError(msg)
    return r.stdout.strip()


def version(app: Path) -> str | None:
    plist = app / "Contents/Info.plist"
    if not plist.exists():
        return None
    with plist.open("rb") as f:
        return plistlib.load(f).get("CFBundleShortVersionString")


def is_running() -> bool:
    if platform.system() != "Darwin":
        return False
    return subprocess.run(["pgrep", "-x", APP_NAME], capture_output=True).returncode == 0


def _wait_closed(timeout: float) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if not is_running():
            return True
        time.sleep(0.5)
    return not is_running()


def quit_app(timeout: float = 15, force: bool = True) -> bool:
    """Quit CapCut before a draft is written (CapCut overwrites drafts it has open).

    1. Polite quit through AppleScript. CapCut may refuse with "User canceled (-128)" when a project or a
       dialog is open.
    2. If it refuses or hangs and `force` is on: SIGTERM, as when macOS shuts down. CapCut auto-saves
       projects continuously ("Auto saved hh:mm" in its title bar), so the last edits are already on disk."""
    if not is_running():
        return True
    try:
        osascript(f'tell application "{APP_NAME}" to quit')
        if _wait_closed(timeout):
            return True
    except RuntimeError:
        pass  # -128 user canceled, or no automation permission: fall through
    if not force:
        return False
    subprocess.run(["pkill", "-TERM", "-x", APP_NAME], capture_output=True)
    return _wait_closed(timeout)


def open_app() -> None:
    _mac()
    subprocess.run(["open", "-a", APP_NAME], check=True)


_KEYS = {"cmd": "command down", "shift": "shift down", "opt": "option down", "alt": "option down", "ctrl": "control down"}


def export_current(shortcut: str = "cmd+e", confirm_after: float = 2.5) -> str:
    """Export the project that is open in CapCut's editor right now, with the dialog's current settings."""
    parts = shortcut.lower().split("+")
    key, mods = parts[-1], [_KEYS[m] for m in parts[:-1]]
    using = f" using {{{', '.join(mods)}}}" if mods else ""
    osascript(f'tell application "{APP_NAME}" to activate')
    time.sleep(0.8)
    osascript(f'tell application "System Events" to keystroke "{key}"{using}')
    time.sleep(confirm_after)
    osascript('tell application "System Events" to key code 36')  # Return = press Export in the dialog
    return "Export started. CapCut shows progress; the file lands in the export folder set in that dialog."
