"""Cross-platform OS helpers for opening generated files and folders."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from src.core.exceptions import DnDScribeError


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
