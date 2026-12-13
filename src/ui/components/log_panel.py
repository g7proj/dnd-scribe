"""Real-time async progress indicator and scrollable activity log panel."""

from __future__ import annotations

from datetime import datetime

import flet as ft

from src.core.pipeline import PipelineStage, ProgressEvent
from src.ui.theme import AppColors, safe_update


class LogPanel(ft.Container):
    """Displays progress bar, current status badge, and live log entries."""

    def __init__(self) -> None:
        """Initialize the log panel controls."""
        self._status_badge = ft.Text(
            "Idle",
            size=12,
            weight=ft.FontWeight.W_600,
            color=AppColors.TEXT_MUTED,
        )
        self._file_counter = ft.Text(
            "",
            size=12,
            color=AppColors.TEXT_MUTED,
        )
        self._progress_bar = ft.ProgressBar(
            value=0.0,
            color=AppColors.PRIMARY,
            bgcolor=AppColors.SURFACE_ALT,
        )
        self._log_list = ft.ListView(
            expand=True,
            spacing=4,
            auto_scroll=True,
        )
        clear_btn = ft.TextButton(
            content="Clear Logs",
            icon=ft.Icons.DELETE_OUTLINE,
            on_click=lambda _: self.clear(),
        )

        header = ft.Row(
            controls=[
                ft.Row(
                    controls=[
                        ft.Text("Activity Log", size=15, weight=ft.FontWeight.W_600),
                        self._status_badge,
                    ],
                    spacing=12,
                ),
                ft.Row(
                    controls=[self._file_counter, clear_btn],
                    spacing=8,
                ),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        )

        log_box = ft.Container(
            content=self._log_list,
            height=210,
            padding=ft.Padding.all(10),
            bgcolor=AppColors.BACKGROUND,
            border=ft.Border.all(1, AppColors.BORDER),
            border_radius=8,
        )

        super().__init__(
            content=ft.Column(
                controls=[header, self._progress_bar, log_box],
                spacing=10,
            ),
            padding=ft.Padding.all(16),
            bgcolor=AppColors.SURFACE,
            border=ft.Border.all(1, AppColors.BORDER),
            border_radius=12,
        )

    def handle_event(self, event: ProgressEvent) -> None:
        """Update progress bar, status label, and append a formatted log line.

        Args:
            event: Typed progress event emitted by ``TranscriptionPipeline``.
        """
        self._progress_bar.value = max(0.0, min(1.0, event.progress))
        if event.total_files > 0:
            self._file_counter.value = f"File {event.file_index} of {event.total_files}"
        else:
            self._file_counter.value = ""

        stage_label = event.stage.value.replace("_", " ").title()
        self._status_badge.value = stage_label
        if event.is_error or event.stage == PipelineStage.FAILED:
            self._status_badge.color = AppColors.ERROR
            line_color = AppColors.ERROR
        elif event.stage == PipelineStage.COMPLETED:
            self._status_badge.color = AppColors.SUCCESS
            line_color = AppColors.SUCCESS
        elif event.stage in (
            PipelineStage.SKIPPED,
            PipelineStage.CANCELLED,
            PipelineStage.WAITING,
        ):
            self._status_badge.color = AppColors.WARNING
            line_color = AppColors.WARNING
        else:
            self._status_badge.color = AppColors.INFO
            line_color = AppColors.TEXT_PRIMARY

        self.append_message(event.message, color=line_color)

    def append_message(self, message: str, *, color: str = AppColors.TEXT_PRIMARY) -> None:
        """Append a timestamped log line to the activity list.

        Args:
            message: Human-readable log text.
            color: Hex color string for the log entry.
        """
        timestamp = datetime.now().strftime("%H:%M:%S")
        self._log_list.controls.append(
            ft.Text(
                f"[{timestamp}] {message}",
                size=12,
                color=color,
                font_family="monospace",
                selectable=True,
            )
        )
        safe_update(self)

    def set_idle(self, label: str = "Idle") -> None:
        """Reset the status badge while keeping existing log history."""
        self._status_badge.value = label
        self._status_badge.color = AppColors.TEXT_MUTED
        safe_update(self)

    def clear(self) -> None:
        """Clear all log lines and reset progress indicators."""
        self._log_list.controls.clear()
        self._progress_bar.value = 0.0
        self._file_counter.value = ""
        self._status_badge.value = "Idle"
        self._status_badge.color = AppColors.TEXT_MUTED
        safe_update(self)
