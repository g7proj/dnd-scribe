"""Unit tests for frozen packaging path resolution and bundled app icons."""

from __future__ import annotations

import os
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from src.main import configure_windows_clr_runtime
from src.ui.app import resolve_app_icon_path, resolve_resource_root, resolve_web_dir

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "src" / "ui" / "assets"
EXE_CONFIG_PATH = ROOT_DIR / "packaging" / "DnD Scribe.exe.config"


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


def test_windows_exe_config_enables_load_from_remote_sources() -> None:
    """Bundled Windows .exe.config must enable loadFromRemoteSources."""
    assert EXE_CONFIG_PATH.is_file(), f"Missing Windows exe.config: {EXE_CONFIG_PATH}"
    tree = ET.parse(EXE_CONFIG_PATH)
    root = tree.getroot()
    assert root.tag == "configuration"
    runtime_el = root.find("runtime")
    assert runtime_el is not None
    load_el = runtime_el.find("loadFromRemoteSources")
    assert load_el is not None
    assert load_el.attrib.get("enabled") == "true"


def test_configure_windows_clr_runtime_behavior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Set PYTHONNET_NETFX_CONFIG_FILE only in frozen Windows builds."""
    fake_exe = tmp_path / "DnD Scribe.exe"
    fake_exe.write_bytes(b"EXE")
    fake_cfg = tmp_path / "DnD Scribe.exe.config"
    fake_cfg.write_text("<configuration/>", encoding="utf-8")

    monkeypatch.delenv("PYTHONNET_NETFX_CONFIG_FILE", raising=False)
    monkeypatch.setattr("src.main.sys.executable", str(fake_exe))

    # Non-frozen: no-op
    monkeypatch.delattr("src.main.sys.frozen", raising=False)
    monkeypatch.setattr("src.main.sys.platform", "win32")
    assert configure_windows_clr_runtime() is None

    # Frozen on non-Windows: no-op
    monkeypatch.setattr("src.main.sys.frozen", True, raising=False)
    monkeypatch.setattr("src.main.sys.platform", "darwin")
    assert configure_windows_clr_runtime() is None

    # Frozen on Windows: sets env var
    monkeypatch.setattr("src.main.sys.platform", "win32")
    result = configure_windows_clr_runtime()
    assert result == fake_cfg.resolve()
    assert os.environ.get("PYTHONNET_NETFX_CONFIG_FILE") == str(fake_cfg.resolve())

    # Does not overwrite an already configured value
    monkeypatch.setenv("PYTHONNET_NETFX_CONFIG_FILE", "C:\\custom.config")
    result_existing = configure_windows_clr_runtime()
    assert result_existing == fake_cfg.resolve()
    assert os.environ["PYTHONNET_NETFX_CONFIG_FILE"] == "C:\\custom.config"
