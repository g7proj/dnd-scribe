"""Desktop window launcher powered by pywebview."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import webview
from webview.dom import DOMEventHandler

from src.ui.bridge import DesktopBridge

logger = logging.getLogger(__name__)


def resolve_resource_root() -> Path:
    """Resolve the UI resource root directory for source and frozen builds.

    When packaged with PyInstaller, bundled assets live under
    ``Path(sys._MEIPASS) / "src" / "ui"``. In source checkouts they live next
    to this module.

    Returns:
        Absolute or resolved path containing ``web/`` and ``assets/``.
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if isinstance(meipass, str) and meipass:
            return Path(meipass) / "src" / "ui"
    return Path(__file__).resolve().parent


def resolve_web_dir() -> Path:
    """Return the path to the offline static web UI directory."""
    return resolve_resource_root() / "web"


def resolve_app_icon_path(platform: str | None = None) -> Path | None:
    """Locate the platform-appropriate desktop application icon if present.

    Args:
        platform: Optional OS platform string (defaults to ``sys.platform``).

    Returns:
        Path to an existing icon file suitable for the target platform, or
        ``None`` if no matching icon file is available.
    """
    plat = platform if platform is not None else sys.platform
    assets_dir = resolve_resource_root() / "assets"
    if plat.startswith("win"):
        # WinForms System.Drawing.Icon only supports .ico files.
        candidates: tuple[Path, ...] = (assets_dir / "icon.ico",)
    elif plat == "darwin":
        candidates = (assets_dir / "icon.icns", assets_dir / "icon.png")
    else:
        candidates = (assets_dir / "icon.png",)

    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


WEB_DIR = resolve_web_dir()


def _extract_dropped_path(event: Any) -> str | None:
    """Extract ``pywebviewFullPath`` from the first file in a DOM drop event."""
    if not isinstance(event, dict):
        return None
    data_transfer = event.get("dataTransfer")
    if not isinstance(data_transfer, dict):
        return None
    files = data_transfer.get("files")
    if not isinstance(files, list) or not files:
        return None
    first = files[0]
    if not isinstance(first, dict):
        return None
    full_path = first.get("pywebviewFullPath")
    if isinstance(full_path, str) and full_path.strip():
        return full_path.strip()
    return None


def attach_drag_and_drop(window: webview.Window, bridge: DesktopBridge) -> None:
    """Register native DOM drag-and-drop handlers on ``window`` after load.

    Args:
        window: Active ``pywebview.Window`` instance.
        bridge: Desktop bridge receiving auto-detected dropped file/folder paths.
    """

    def _on_drop(event: Any) -> None:
        full_path = _extract_dropped_path(event)
        if full_path:
            bridge.select_input_path(full_path, emit_event=True)
        else:
            logger.debug("Ignoring drop event without pywebviewFullPath.")

    def _register_dom_listeners() -> None:
        dom = getattr(window, "dom", None)
        if dom is None:
            return
        doc = getattr(dom, "document", None)
        events = getattr(doc, "events", None)
        if events is None:
            return
        events.dragenter += DOMEventHandler(
            lambda _e: None,
            prevent_default=True,
            stop_propagation=True,
        )
        events.dragover += DOMEventHandler(
            lambda _e: None,
            prevent_default=True,
            stop_propagation=True,
        )
        events.drop += DOMEventHandler(
            _on_drop,
            prevent_default=True,
            stop_propagation=True,
        )

    window.events.loaded += _register_dom_listeners


def run_desktop_app() -> None:
    """Create and launch the native pywebview desktop window for DnD Scribe."""
    web_dir = resolve_web_dir()
    index_path = web_dir / "index.html"
    if not index_path.is_file():
        raise FileNotFoundError(f"Web UI entrypoint missing: '{index_path}'")

    icon_path = resolve_app_icon_path()
    bridge = DesktopBridge()
    window = webview.create_window(
        title="DnD Scribe",
        url=str(index_path),
        js_api=bridge,
        width=1220,
        height=840,
        min_size=(960, 700),
        background_color="#111113",
        text_select=True,
    )
    if window is None:
        bridge.shutdown()
        raise RuntimeError("Failed to create pywebview desktop window.")

    bridge.set_window(window)
    attach_drag_and_drop(window, bridge)
    window.events.closed += bridge.shutdown
    try:
        webview.start(
            http_server=True,
            icon=str(icon_path) if icon_path is not None else None,
        )
    finally:
        bridge.shutdown()
