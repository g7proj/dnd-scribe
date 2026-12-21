"""Unit tests for frozen packaging path resolution and bundled app icons."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from src.ui.app import resolve_app_icon_path, resolve_resource_root, resolve_web_dir

ASSETS_DIR = Path(__file__).resolve().parent.parent / "src" / "ui" / "assets"


def test_resolve_resource_root_and_web_dir_in_source_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In non-frozen runs, resources resolve next to src/ui/app.py."""
    monkeypatch.delattr("sys.frozen", raising=False)
    monkeypatch.delattr("sys._MEIPASS", raising=False)

    expected_root = Path(__file__).resolve().parent.parent / "src" / "ui"
    assert resolve_resource_root() == expected_root
    assert resolve_web_dir() == expected_root / "web"


def test_resolve_resource_root_and_web_dir_in_frozen_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In PyInstaller frozen builds, resources resolve under sys._MEIPASS/src/ui."""
    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path), raising=False)

    assert resolve_resource_root() == tmp_path / "src" / "ui"
    assert resolve_web_dir() == tmp_path / "src" / "ui" / "web"


def test_resolve_app_icon_path_per_platform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Platform icon selection must enforce .ico on Windows and prefer .icns on macOS."""
    assets_dir = tmp_path / "src" / "ui" / "assets"
    assets_dir.mkdir(parents=True)
    png_icon = assets_dir / "icon.png"
    ico_icon = assets_dir / "icon.ico"
    icns_icon = assets_dir / "icon.icns"

    monkeypatch.setattr("sys.frozen", True, raising=False)
    monkeypatch.setattr("sys._MEIPASS", str(tmp_path), raising=False)

    # Windows must never fall back to .png (WinForms System.Drawing.Icon rejects PNG).
    png_icon.write_bytes(b"\x89PNG\r\n\x1a\n")
    assert resolve_app_icon_path("win32") is None
    assert resolve_app_icon_path("darwin") == png_icon
    assert resolve_app_icon_path("linux") == png_icon

    ico_icon.write_bytes(b"\x00\x00\x01\x00")
    icns_icon.write_bytes(b"icns\x00\x00\x00\x08")

    assert resolve_app_icon_path("win32") == ico_icon
    assert resolve_app_icon_path("darwin") == icns_icon
    assert resolve_app_icon_path("linux") == png_icon


def test_bundled_app_icons_exist_and_have_valid_headers() -> None:
    """Repository icon assets must exist and carry valid PNG/ICO/ICNS headers."""
    png_path = ASSETS_DIR / "icon.png"
    ico_path = ASSETS_DIR / "icon.ico"
    icns_path = ASSETS_DIR / "icon.icns"

    assert png_path.is_file(), f"Missing PNG icon: {png_path}"
    assert ico_path.is_file(), f"Missing ICO icon: {ico_path}"
    assert icns_path.is_file(), f"Missing ICNS icon: {icns_path}"

    png_bytes = png_path.read_bytes()
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(png_bytes) > 5 * 1024

    ico_bytes = ico_path.read_bytes()
    assert ico_bytes[:4] == b"\x00\x00\x01\x00"
    assert len(ico_bytes) > 5 * 1024

    icns_bytes = icns_path.read_bytes()
    assert icns_bytes[:4] == b"icns"
    declared_size = struct.unpack(">I", icns_bytes[4:8])[0]
    assert declared_size == len(icns_bytes)
    assert len(icns_bytes) > 10 * 1024
