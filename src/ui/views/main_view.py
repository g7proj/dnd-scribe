"""Primary workspace view for DnD Scribe."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from src.ui.components.log_panel import LogPanel
from src.ui.components.roster_table import RosterTable
from src.ui.theme import AppColors, safe_update


class MainView(ft.Container):
    """Main desktop view housing input selection, party roster, controls, and logs."""

    def __init__(
        self,
        *,
        roster_table: RosterTable,
        log_panel: LogPanel,
        on_open_settings: Callable[[], Awaitable[None]],
        on_browse_input: Callable[[str], Awaitable[None]],
        on_start_processing: Callable[[str], Awaitable[None]],
        on_cancel_processing: Callable[[], None],
    ) -> None:
        """Initialize the main workspace view.

        Args:
            roster_table: Shared party roster component.
            log_panel: Shared real-time progress and log panel.
            on_open_settings: Async callback opening the Settings drawer.
            on_browse_input: Async callback receiving ``"file"`` or ``"folder"``.
            on_start_processing: Async callback starting transcription in active mode.
            on_cancel_processing: Callback requesting cancellation of the active run.
        """
        self._on_open_settings = on_open_settings
        self._on_browse_input = on_browse_input
        self._on_start_processing = on_start_processing
        self._on_cancel_processing = on_cancel_processing
        self._mode: str = "file"

        self.roster_table = roster_table
        self.log_panel = log_panel

        self._model_badge = ft.Text(
            "Model: Not selected",
            size=12,
            color=AppColors.ACCENT,
            weight=ft.FontWeight.W_600,
        )
        settings_btn = ft.OutlinedButton(
            content="Settings",
            icon=ft.Icons.SETTINGS,
            on_click=self._handle_open_settings,
        )

        top_bar = ft.Row(
            controls=[
                ft.Column(
                    controls=[
                        ft.Text("DnD Scribe", size=24, weight=ft.FontWeight.W_700),
                        ft.Text(
                            "Automated TTRPG transcription, diarization & NotebookLM notes",
                            size=13,
                            color=AppColors.TEXT_MUTED,
                        ),
                    ],
                    spacing=2,
                ),
                ft.Row(
                    controls=[self._model_badge, settings_btn],
                    spacing=14,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

        self._mode_selector = ft.SegmentedButton(
            selected=["file"],
            allow_multiple_selection=False,
            allow_empty_selection=False,
            segments=[
                ft.Segment(
                    value="file",
                    label=ft.Text("Single File"),
                    icon=ft.Icon(ft.Icons.AUDIO_FILE),
                ),
                ft.Segment(
                    value="folder",
                    label=ft.Text("Batch Folder"),
                    icon=ft.Icon(ft.Icons.FOLDER_OPEN),
                ),
            ],
            on_change=self._handle_mode_change,
        )

        self._browse_btn = ft.FilledButton(
            content="Browse Audio File",
            icon=ft.Icons.AUDIO_FILE,
            on_click=self._handle_browse_click,
        )
        self._selected_path_text = ft.Text(
            "No file selected (.aac, .m4a, .wav, .mp3, .ogg)",
            size=13,
            color=AppColors.TEXT_MUTED,
            expand=True,
            selectable=True,
        )
        self._mode_hint_text = ft.Text(
            "Audio is automatically optimized to mono 64 kbps MP3 before upload.",
            size=12,
            color=AppColors.TEXT_MUTED,
        )

        input_card = ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text("Session Input", size=15, weight=ft.FontWeight.W_600),
                            self._mode_selector,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        controls=[self._browse_btn, self._selected_path_text],
                        spacing=12,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    self._mode_hint_text,
                ],
                spacing=10,
            ),
            padding=ft.Padding.all(16),
            bgcolor=AppColors.SURFACE,
            border=ft.Border.all(1, AppColors.BORDER),
            border_radius=12,
        )

        self._start_btn = ft.FilledButton(
            content="Start Transcription",
            icon=ft.Icons.PLAY_ARROW,
            bgcolor=AppColors.PRIMARY,
            color=AppColors.TEXT_PRIMARY,
            on_click=self._handle_start_click,
        )
        self._cancel_btn = ft.OutlinedButton(
            content="Cancel",
            icon=ft.Icons.STOP,
            disabled=True,
            on_click=self._handle_cancel_click,
        )

        action_bar = ft.Row(
            controls=[self._start_btn, self._cancel_btn],
            spacing=12,
        )

        content_column = ft.Column(
            controls=[
                top_bar,
                input_card,
                self.roster_table,
                action_bar,
                self.log_panel,
            ],
            spacing=16,
            scroll=ft.ScrollMode.AUTO,
            expand=True,
        )

        super().__init__(
            content=content_column,
            padding=ft.Padding.all(20),
            expand=True,
        )

    @property
    def input_mode(self) -> str:
        """Return the active input mode (``'file'`` or ``'folder'``)."""
        return self._mode

    def set_selected_model_label(self, model_id: str) -> None:
        """Update the top-bar badge displaying the selected Gemini model."""
        self._model_badge.value = (
            f"Model: {model_id}" if model_id else "Model: Not selected"
        )
        safe_update(self)

    def set_selected_input_path(self, path_str: str) -> None:
        """Update the displayed path for the selected file or folder."""
        if path_str:
            self._selected_path_text.value = path_str
            self._selected_path_text.color = AppColors.TEXT_PRIMARY
        else:
            self._selected_path_text.value = (
                "No file selected (.aac, .m4a, .wav, .mp3, .ogg)"
                if self._mode == "file"
                else "No folder selected"
            )
            self._selected_path_text.color = AppColors.TEXT_MUTED
        safe_update(self)

    def set_running(self, running: bool) -> None:
        """Toggle Start/Cancel/Browse/Mode controls while the pipeline runs."""
        self._start_btn.disabled = running
        self._cancel_btn.disabled = not running
        self._browse_btn.disabled = running
        self._mode_selector.disabled = running
        safe_update(self)

    def _handle_mode_change(self) -> None:
        selected = self._mode_selector.selected
        self._mode = selected[0] if selected else "file"
        if self._mode == "file":
            self._browse_btn.content = "Browse Audio File"
            self._browse_btn.icon = ft.Icons.AUDIO_FILE
            self._mode_hint_text.value = (
                "Audio is automatically optimized to mono 64 kbps MP3 before upload."
            )
        else:
            self._browse_btn.content = "Browse Session Folder"
            self._browse_btn.icon = ft.Icons.FOLDER_OPEN
            self._mode_hint_text.value = (
                "Batch mode automatically skips files that already have a *_notes.md output."
            )
        self.set_selected_input_path("")

    async def _handle_open_settings(self) -> None:
        await self._on_open_settings()

    async def _handle_browse_click(self) -> None:
        await self._on_browse_input(self._mode)

    async def _handle_start_click(self) -> None:
        await self._on_start_processing(self._mode)

    def _handle_cancel_click(self) -> None:
        self._on_cancel_processing()
