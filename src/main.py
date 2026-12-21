"""Desktop entrypoint for DnD Scribe."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path


def configure_windows_clr_runtime() -> Path | None:
    """Point ``pythonnet`` at ``<exe>.config`` in frozen Windows builds.

    Portable ``.zip`` downloads carry Windows Mark of the Web
    (``Zone.Identifier``), which can cause .NET Framework to reject
    ``Python.Runtime.dll`` unless ``loadFromRemoteSources`` is enabled via
    the executable config file.

    Returns:
        Path to the configured ``.exe.config`` file when applied, otherwise
        ``None``.
    """
    if not sys.platform.startswith("win") or not getattr(sys, "frozen", False):
        return None

    exe_path = Path(sys.executable).resolve()
    config_path = exe_path.with_name(f"{exe_path.name}.config")
    if not config_path.is_file():
        return None

    if "PYTHONNET_NETFX_CONFIG_FILE" not in os.environ:
        os.environ["PYTHONNET_NETFX_CONFIG_FILE"] = str(config_path)
    return config_path


def main() -> None:
    """Configure runtime/logging and launch the pywebview desktop application."""
    configure_windows_clr_runtime()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    from src.ui.app import run_desktop_app

    run_desktop_app()


if __name__ == "__main__":
    main()
