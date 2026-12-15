"""Desktop entrypoint for DnD Scribe."""

from __future__ import annotations

import logging

from src.ui.app import run_desktop_app


def main() -> None:
    """Configure root logging and launch the pywebview desktop application."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    run_desktop_app()


if __name__ == "__main__":
    main()
