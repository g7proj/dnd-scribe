"""Cross-platform visual theme tokens and Flet theme configuration."""

from __future__ import annotations

import contextlib

import flet as ft


class AppColors:
    """Semantic palette tokens for DnD Scribe's dark-slate desktop theme."""

    BACKGROUND = "#0F172A"
    SURFACE = "#1E293B"
    SURFACE_ALT = "#263449"
    BORDER = "#334155"
    PRIMARY = "#6366F1"
    ACCENT = "#F59E0B"
    TEXT_PRIMARY = "#F8FAFC"
    TEXT_MUTED = "#94A3B8"
    INFO = "#38BDF8"
    SUCCESS = "#22C55E"
    WARNING = "#F59E0B"
    ERROR = "#EF4444"


def safe_update(control: ft.Control) -> None:
    """Update a Flet control only if it is currently mounted on a Page.

    In Flet 1.x, accessing ``control.page`` or calling ``control.update()``
    before the control is attached to a ``Page`` raises ``RuntimeError``.

    Args:
        control: Flet control instance to refresh.
    """
    with contextlib.suppress(RuntimeError):
        control.update()


def build_theme() -> ft.Theme:
    """Create the Flet Material 3 theme used by the desktop window.

    Returns:
        Configured ``ft.Theme`` instance.
    """
    return ft.Theme(
        color_scheme_seed=AppColors.PRIMARY,
        use_material3=True,
    )
