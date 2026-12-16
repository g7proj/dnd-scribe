"""Desktop window launcher powered by pywebview."""

from __future__ import annotations

from pathlib import Path

import webview

from src.ui.bridge import DesktopBridge

WEB_DIR = Path(__file__).resolve().parent / "web"


def run_desktop_app() -> None:
    """Create and launch the native pywebview desktop window for DnD Scribe."""
    index_path = WEB_DIR / "index.html"
    if not index_path.is_file():
        raise FileNotFoundError(f"Web UI entrypoint missing: '{index_path}'")

    bridge = DesktopBridge()
    window = webview.create_window(
        title="DnD Scribe",
        url=str(index_path),
        js_api=bridge,
        width=1220,
        height=840,
        min_size=(960, 700),
        background_color="#0B0F19",
        text_select=True,
    )
    if window is None:
        bridge.shutdown()
        raise RuntimeError("Failed to create pywebview desktop window.")

    bridge.set_window(window)
    window.events.closed += bridge.shutdown
    try:
        webview.start(http_server=True)
    finally:
        bridge.shutdown()
