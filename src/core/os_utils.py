"""Cross-platform OS helpers for opening generated files and folders."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from src.core.exceptions import DnDScribeError

logger = logging.getLogger(__name__)


def _sanitize_notification_text(value: str, max_len: int = 240) -> str:
    """Normalize notification text to a single bounded line without control characters."""
    cleaned = value.replace("\r", " ").replace("\n", " ").replace("\x00", " ").strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def open_path_in_default_app(path: Path) -> None:
    """Open a file or directory using the operating system's default handler.

    Args:
        path: Existing file or directory path to open.

    Raises:
        DnDScribeError: If ``path`` does not exist or launching the handler fails.
    """
    if not path.exists():
        raise DnDScribeError(
            f"Path does not exist: '{path}'",
            user_message=f"Cannot open '{path.name}' because it no longer exists.",
        )

    try:
        if sys.platform.startswith("win"):
            startfile = getattr(os, "startfile", None)
            if startfile is not None:
                startfile(str(path))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        raise DnDScribeError(
            f"Failed to open '{path}': {exc}",
            user_message=f"Could not open '{path.name}': {exc}",
        ) from exc


def reveal_in_file_manager(path: Path) -> None:
    """Open the containing folder and highlight ``path`` when supported.

    Args:
        path: File or directory path to reveal.

    Raises:
        DnDScribeError: If the target folder does not exist or cannot be opened.
    """
    target = path if path.exists() else path.parent
    if not target.exists():
        raise DnDScribeError(
            f"Folder does not exist: '{target}'",
            user_message=f"Folder '{target}' does not exist.",
        )

    try:
        if sys.platform.startswith("win"):
            if target.is_file():
                subprocess.Popen(["explorer", f"/select,{target}"])
            else:
                startfile = getattr(os, "startfile", None)
                if startfile is not None:
                    startfile(str(target))
        elif sys.platform == "darwin":
            if target.is_file():
                subprocess.Popen(["open", "-R", str(target)])
            else:
                subprocess.Popen(["open", str(target)])
        else:
            folder = target if target.is_dir() else target.parent
            subprocess.Popen(["xdg-open", str(folder)])
    except OSError as exc:
        raise DnDScribeError(
            f"Failed to reveal '{target}': {exc}",
            user_message=f"Could not open folder for '{target.name}': {exc}",
        ) from exc


def send_desktop_notification(title: str, message: str) -> bool:
    """Send a best-effort, non-blocking desktop notification using OS tools.

    Uses zero third-party dependencies and passes user-visible text outside
    shell/script interpolation (environment variables on Windows, ``argv`` on
    macOS and Linux) to avoid injection. Failures are logged at debug level
    and never raise.

    Args:
        title: Notification title.
        message: Notification body text.

    Returns:
        ``True`` if a notification command was launched, ``False`` otherwise.
    """
    safe_title = _sanitize_notification_text(title, max_len=120)
    safe_message = _sanitize_notification_text(message, max_len=240)
    if not safe_title and not safe_message:
        return False

    try:
        if sys.platform.startswith("win"):
            ps_script = (
                "$ErrorActionPreference = 'SilentlyContinue'; "
                "[Windows.UI.Notifications.ToastNotificationManager, "
                "Windows.UI.Notifications, ContentType = WindowsRuntime] > $null; "
                "[Windows.Data.Xml.Dom.XmlDocument, "
                "Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null; "
                "$t = [System.Security.SecurityElement]::Escape($env:DND_SCRIBE_TITLE); "
                "$m = [System.Security.SecurityElement]::Escape($env:DND_SCRIBE_MSG); "
                "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument; "
                "$xml.LoadXml(\"<toast><visual><binding template='ToastText02'>"
                "<text id='1'>$t</text><text id='2'>$m</text>"
                "</binding></visual></toast>\"); "
                "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml); "
                "[Windows.UI.Notifications.ToastNotificationManager]::"
                "CreateToastNotifier('DnD Scribe').Show($toast)"
            )
            env = {
                **os.environ,
                "DND_SCRIBE_TITLE": safe_title,
                "DND_SCRIBE_MSG": safe_message,
            }
            subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-NonInteractive",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    ps_script,
                ],
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True

        if sys.platform == "darwin":
            script = (
                "on run argv\n"
                "display notification (item 2 of argv) with title (item 1 of argv)\n"
                "end run"
            )
            subprocess.Popen(
                ["osascript", "-e", script, "--", safe_title, safe_message],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True

        notify_bin = shutil.which("notify-send")
        if not notify_bin:
            logger.debug("Desktop notifications unavailable: 'notify-send' not found.")
            return False

        subprocess.Popen(
            [notify_bin, "--", safe_title, safe_message],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as exc:
        logger.debug("Failed to send desktop notification: %s", exc)
        return False
