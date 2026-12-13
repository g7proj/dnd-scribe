"""Desktop entrypoint for DnD Scribe."""

from __future__ import annotations

import logging

import flet as ft

from src.ui.app import DnDScribeApp


async def _flet_main(page: ft.Page) -> None:
    app = DnDScribeApp(page)
    await app.initialize()


def main() -> None:
    """Configure root logging and launch the Flet desktop application."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    ft.run(_flet_main)


if __name__ == "__main__":
    main()
