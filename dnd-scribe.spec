# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec file for DnD Scribe portable desktop builds."""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

ROOT_DIR = Path(SPECPATH)  # type: ignore[name-defined]


def _read_app_version() -> str:
    """Read ``__version__`` from ``src/__init__.py``."""
    init_text = (ROOT_DIR / "src" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_text)
    if not match:
        raise RuntimeError("Could not determine __version__ from src/__init__.py")
    return match.group(1)


APP_VERSION = _read_app_version()

datas: list[tuple[str, str]] = [
    ("src/ui/web", "src/ui/web"),
    ("src/ui/assets", "src/ui/assets"),
]
datas += collect_data_files("imageio_ffmpeg")
datas += collect_data_files("certifi")

webview_datas, webview_binaries, webview_hiddenimports = collect_all("webview")
datas += webview_datas
binaries = list(webview_binaries)

hiddenimports = list(webview_hiddenimports) + [
    "bottle",
    "proxy_tools",
    "pydantic",
    "platformdirs",
    "google.genai",
    "imageio_ffmpeg",
]

if sys.platform.startswith("win"):
    pn_datas, pn_binaries, pn_hiddenimports = collect_all("pythonnet")
    cl_datas, cl_binaries, cl_hiddenimports = collect_all("clr_loader")
    datas += pn_datas + cl_datas
    binaries += pn_binaries + cl_binaries
    hiddenimports += pn_hiddenimports + cl_hiddenimports + [
        "clr",
        "clr_loader",
        "pythonnet",
        "webview.platforms.winforms",
        "webview.platforms.edgechromium",
    ]
    icon_file = "src/ui/assets/icon.ico"
elif sys.platform == "darwin":
    hiddenimports += [
        "webview.platforms.cocoa",
        "objc",
        "Foundation",
        "AppKit",
        "WebKit",
        "Cocoa",
    ]
    icon_file = "src/ui/assets/icon.icns"
else:
    icon_file = "src/ui/assets/icon.png"

excludes = [
    "flet",
    "flet_desktop",
    "tkinter",
    "pytest",
    "mypy",
    "ruff",
    "IPython",
    "matplotlib",
    "numpy",
    "scipy",
    "pandas",
]

a = Analysis(
    ["src/main.py"],
    pathex=[str(ROOT_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="DnD Scribe",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_file,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="DnD Scribe",
)

if sys.platform.startswith("win"):
    shutil.copy2(
        ROOT_DIR / "packaging" / "DnD Scribe.exe.config",
        Path(DISTPATH) / "DnD Scribe" / "DnD Scribe.exe.config",  # type: ignore[name-defined]
    )

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="DnD Scribe.app",
        icon="src/ui/assets/icon.icns",
        bundle_identifier="io.github.g7proj.dndscribe",
        info_plist={
            "CFBundleName": "DnD Scribe",
            "CFBundleDisplayName": "DnD Scribe",
            "CFBundleShortVersionString": APP_VERSION,
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "12.0",
        },
    )
