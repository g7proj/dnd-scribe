"""Main Flet application coordinator wiring UI views to core services."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import flet as ft

from src.core.audio_converter import SUPPORTED_AUDIO_EXTENSIONS
from src.core.config_manager import (
    AppConfig,
    CampaignPreset,
    ChunkingConfig,
    ConfigManager,
    PartyMember,
    SecretRedactingFilter,
)
from src.core.exceptions import (
    AuthenticationError,
    ConfigurationError,
    DnDScribeError,
    RateLimitError,
)
from src.core.gemini_client import GeminiClient, ModelInfo, filter_transcription_models
from src.core.pipeline import BatchSummary, ProgressEvent, TranscriptionPipeline
from src.ui.components.log_panel import LogPanel
from src.ui.components.roster_table import RosterTable
from src.ui.theme import AppColors, build_theme
from src.ui.views.main_view import MainView
from src.ui.views.settings_drawer import SettingsDrawer

logger = logging.getLogger(__name__)


class DnDScribeApp:
    """Coordinates desktop UI controls with asynchronous core services."""

    def __init__(self, page: ft.Page, config_manager: ConfigManager | None = None) -> None:
        """Initialize the Flet application shell and attach views.

        Args:
            page: Active Flet ``Page`` instance.
            config_manager: Optional configuration manager override.
        """
        self._page = page
        self._config_manager = config_manager or ConfigManager()
        self._config = AppConfig()
        self._selected_input_path: Path | None = None
        self._cancel_event: asyncio.Event | None = None
        self._is_running = False
        self._all_fetched_models: list[ModelInfo] = []

        self._secret_filter = SecretRedactingFilter()
        logging.getLogger().addFilter(self._secret_filter)

        self._file_picker = ft.FilePicker()
        self._page.services.append(self._file_picker)

        self._log_panel = LogPanel()
        self._roster_table = RosterTable(
            on_select_preset=self._handle_select_preset,
            on_save_preset=self._handle_save_preset,
            on_delete_preset=self._handle_delete_preset,
        )
        self._settings_drawer = SettingsDrawer(
            on_save_settings=self._handle_save_settings,
            on_refresh_models=self._handle_refresh_models,
            on_toggle_preview_models=self._handle_toggle_preview_models,
            on_close=self._close_settings_drawer,
        )
        self._main_view = MainView(
            roster_table=self._roster_table,
            log_panel=self._log_panel,
            on_open_settings=self._open_settings_drawer,
            on_browse_input=self._handle_browse_input,
            on_start_processing=self._handle_start_processing,
            on_cancel_processing=self._handle_cancel_processing,
        )

    async def initialize(self) -> None:
        """Configure window properties, load saved config, and refresh models if ready."""
        self._page.title = "DnD Scribe"
        self._page.theme = build_theme()
        self._page.theme_mode = ft.ThemeMode.DARK
        self._page.bgcolor = AppColors.BACKGROUND
        self._page.padding = 0
        self._page.window.width = 1040
        self._page.window.height = 820
        self._page.window.min_width = 820
        self._page.window.min_height = 680

        self._page.end_drawer = self._settings_drawer
        self._page.add(self._main_view)

        try:
            self._config = await asyncio.to_thread(self._config_manager.load)
        except ConfigurationError as exc:
            self._show_error_dialog("Configuration Error", exc.user_message)
            self._config = AppConfig()

        if self._config.api_key:
            self._secret_filter.set_secret(self._config.api_key)

        self._sync_ui_from_config()
        self._log_panel.append_message(
            "Ready. Select an audio file or session folder to begin.",
            color=AppColors.TEXT_MUTED,
        )

        if self._config.api_key:
            self._page.run_task(self._handle_refresh_models, self._config.api_key)

    def _sync_ui_from_config(self) -> None:
        active_members = self._config_manager.get_active_members(self._config)
        self._roster_table.load_state(
            presets=self._config.presets,
            active_preset=self._config.active_preset,
            members=active_members,
        )
        self._settings_drawer.load_values(
            api_key=self._config.api_key,
            selected_model=self._config.selected_model,
            system_prompt=self._config.system_prompt,
            show_preview_models=self._config.show_preview_models,
            chunking=self._config.chunking_config,
        )
        self._main_view.set_selected_model_label(self._config.selected_model)

    async def _persist_config(self, updated: AppConfig) -> bool:
        try:
            await asyncio.to_thread(self._config_manager.save, updated)
        except ConfigurationError as exc:
            self._show_error_dialog("Save Failed", exc.user_message)
            return False

        self._config = updated
        if updated.api_key:
            self._secret_filter.set_secret(updated.api_key)
        return True

    async def _open_settings_drawer(self) -> None:
        await self._page.show_end_drawer()  # type: ignore[no-untyped-call]
        if self._config.api_key and not self._settings_drawer.has_loaded_models:
            self._page.run_task(self._handle_refresh_models, self._config.api_key)

    async def _close_settings_drawer(self) -> None:
        await self._page.close_end_drawer()  # type: ignore[no-untyped-call]

    async def _handle_refresh_models(self, api_key: str) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            self._settings_drawer.set_loading_models(
                False,
                "Enter an API key first to load Gemini models.",
                is_error=True,
            )
            self._page.update()
            return

        self._secret_filter.set_secret(cleaned_key)
        self._settings_drawer.set_loading_models(True, "Fetching available Gemini models...")
        self._page.update()
        try:
            client = GeminiClient(cleaned_key)
            models = await client.list_generate_content_models()
        except DnDScribeError as exc:
            self._settings_drawer.set_loading_models(False, exc.user_message, is_error=True)
            self._log_panel.append_message(exc.user_message, color=AppColors.ERROR)
            self._page.update()
            return
        except Exception as exc:
            logger.exception("Unexpected error fetching Gemini models")
            err_msg = f"Unable to fetch models: {exc}"
            self._settings_drawer.set_loading_models(
                False,
                err_msg,
                is_error=True,
            )
            self._log_panel.append_message(err_msg, color=AppColors.ERROR)
            self._page.update()
            return

        self._all_fetched_models = models
        self._apply_model_filter(
            include_preview=self._settings_drawer.show_preview_models
        )

    def _handle_toggle_preview_models(self, show_preview: bool) -> None:
        if self._all_fetched_models:
            self._apply_model_filter(include_preview=show_preview)

    def _apply_model_filter(self, *, include_preview: bool) -> None:
        visible_models = filter_transcription_models(
            self._all_fetched_models,
            include_preview_and_dated=include_preview,
        )
        all_compatible = filter_transcription_models(
            self._all_fetched_models,
            include_preview_and_dated=True,
        )
        hidden_preview_count = max(0, len(all_compatible) - len(visible_models))

        self._settings_drawer.set_models(
            visible_models,
            preferred_model=self._config.selected_model,
        )
        if visible_models:
            if not include_preview and hidden_preview_count > 0:
                status = (
                    f"Showing {len(visible_models)} Gemini 4+ models "
                    f"({hidden_preview_count} preview/dated hidden)."
                )
            else:
                status = f"Showing {len(visible_models)} Gemini 4+ models."
            self._settings_drawer.set_loading_models(False, status)
        elif not include_preview and hidden_preview_count > 0:
            self._settings_drawer.set_loading_models(
                False,
                f"No stable Gemini 4+ models found ({hidden_preview_count} preview/dated "
                "available — enable 'Show preview & dated models').",
            )
        else:
            self._settings_drawer.set_loading_models(
                False,
                "No compatible Gemini 4+ models were returned for this key.",
                is_error=True,
            )
        self._page.update()

    async def _handle_save_settings(
        self,
        api_key: str,
        selected_model: str,
        system_prompt: str,
        show_preview_models: bool,
        chunking: ChunkingConfig,
    ) -> None:
        cleaned_key = api_key.strip()
        cleaned_model = selected_model.strip()
        key_changed = cleaned_key != self._config.api_key

        updated = self._config.model_copy(
            update={
                "api_key": cleaned_key,
                "selected_model": cleaned_model,
                "system_prompt": system_prompt,
                "show_preview_models": show_preview_models,
                "enable_chunking": chunking.enabled,
                "chunk_duration_minutes": chunking.chunk_duration_minutes,
                "chunk_overlap_seconds": chunking.overlap_seconds,
                "request_delay_seconds": chunking.request_delay_seconds,
            }
        )
        if not await self._persist_config(updated):
            return

        self._main_view.set_selected_model_label(updated.selected_model)
        if cleaned_key and (
            not cleaned_model
            or not self._settings_drawer.has_loaded_models
            or key_changed
        ):
            await self._handle_refresh_models(cleaned_key)
            if not cleaned_model and self._settings_drawer.has_loaded_models:
                self._settings_drawer.set_loading_models(
                    False,
                    "API key saved & models loaded — select your preferred Gemini model "
                    "and click Save Settings.",
                )
                self._show_snack("API key saved. Select a Gemini model from the dropdown.")
                self._page.update()
                return

        self._show_snack("Settings saved locally.")
        await self._close_settings_drawer()

    def _handle_select_preset(self, preset_name: str) -> None:
        updated = self._config.model_copy(update={"active_preset": preset_name})
        self._config = updated
        members = self._config_manager.get_active_members(updated)
        self._roster_table.set_members(members)
        self._page.run_task(self._persist_config, updated)

    def _handle_save_preset(self, preset_name: str, members: list[PartyMember]) -> None:
        cleaned_name = preset_name.strip()
        if not cleaned_name:
            self._show_snack("Enter a campaign preset name before saving.", is_error=True)
            return

        preset = CampaignPreset(name=cleaned_name, members=members)
        updated = self._config_manager.upsert_preset(self._config, preset)
        self._page.run_task(self._save_and_sync_preset, updated, f"Saved preset '{cleaned_name}'.")

    def _handle_delete_preset(self, preset_name: str) -> None:
        updated = self._config_manager.delete_preset(self._config, preset_name)
        self._page.run_task(
            self._save_and_sync_preset,
            updated,
            f"Deleted preset '{preset_name}'.",
        )

    async def _save_and_sync_preset(self, updated: AppConfig, message: str) -> None:
        if await self._persist_config(updated):
            self._sync_ui_from_config()
            self._show_snack(message)

    async def _handle_browse_input(self, mode: str) -> None:
        initial_dir = self._config.last_input_dir
        if mode == "file":
            extensions = sorted(ext.lstrip(".") for ext in SUPPORTED_AUDIO_EXTENSIONS)
            files = await self._file_picker.pick_files(
                dialog_title="Select Session Audio Recording",
                initial_directory=initial_dir,
                file_type=ft.FilePickerFileType.CUSTOM,
                allowed_extensions=extensions,
                allow_multiple=False,
            )
            if not files or not files[0].path:
                return
            chosen = Path(files[0].path)
            self._selected_input_path = chosen
            self._main_view.set_selected_input_path(str(chosen))
            await self._remember_last_dir(str(chosen.parent))
        else:
            folder = await self._file_picker.get_directory_path(
                dialog_title="Select Session Recordings Folder",
                initial_directory=initial_dir,
            )
            if not folder:
                return
            chosen = Path(folder)
            self._selected_input_path = chosen
            self._main_view.set_selected_input_path(str(chosen))
            await self._remember_last_dir(str(chosen))

    async def _remember_last_dir(self, directory: str) -> None:
        updated = self._config.model_copy(update={"last_input_dir": directory})
        await self._persist_config(updated)

    async def _handle_start_processing(self, mode: str) -> None:
        if self._is_running:
            return

        if not self._config.api_key:
            self._show_error_dialog(
                "Missing API Key",
                "Please enter and save your Gemini API key in Settings first.",
            )
            await self._open_settings_drawer()
            return

        if not self._config.selected_model:
            self._show_error_dialog(
                "No Model Selected",
                "Please select a Gemini model in Settings before starting.",
            )
            await self._open_settings_drawer()
            return

        if self._selected_input_path is None:
            target_label = "audio file" if mode == "file" else "session folder"
            self._show_snack(f"Please select a {target_label} first.", is_error=True)
            return

        target_path = self._selected_input_path
        party_members = self._roster_table.get_members()
        self._cancel_event = asyncio.Event()
        self._is_running = True
        self._main_view.set_running(True)

        self._page.run_task(self._run_pipeline_task, target_path, party_members)

    def _handle_cancel_processing(self) -> None:
        if self._cancel_event is not None and not self._cancel_event.is_set():
            self._cancel_event.set()
            self._log_panel.append_message(
                "Cancellation requested; finishing cleanup safely...",
                color=AppColors.WARNING,
            )

    async def _run_pipeline_task(
        self,
        target_path: Path,
        party_members: list[PartyMember],
    ) -> None:
        def on_progress(event: ProgressEvent) -> None:
            self._log_panel.handle_event(event)

        try:
            client = GeminiClient(self._config.api_key)
            pipeline = TranscriptionPipeline(gemini_client=client)
            summary = await pipeline.run(
                target_path,
                model=self._config.selected_model,
                prompt_template=self._config.system_prompt,
                party_members=party_members,
                skip_existing_in_batch=True,
                chunking=self._config.chunking_config,
                on_progress=on_progress,
                cancel_event=self._cancel_event,
            )
            self._report_summary(summary)
        except (AuthenticationError, RateLimitError) as exc:
            self._show_error_dialog("Gemini API Error", exc.user_message)
        except DnDScribeError as exc:
            self._log_panel.append_message(exc.user_message, color=AppColors.ERROR)
            self._show_error_dialog("Processing Error", exc.user_message)
        except Exception as exc:
            logger.exception("Unexpected pipeline failure")
            msg = f"Unexpected error: {exc}"
            self._log_panel.append_message(msg, color=AppColors.ERROR)
            self._show_error_dialog("Unexpected Error", msg)
        finally:
            self._is_running = False
            self._cancel_event = None
            self._main_view.set_running(False)
            self._log_panel.set_idle()

    def _report_summary(self, summary: BatchSummary) -> None:
        if summary.cancelled:
            self._show_snack("Processing cancelled.", is_error=False)
            return

        if summary.processed == 0 and summary.skipped == 0 and summary.failed == 0:
            self._show_snack("No supported audio files found.", is_error=False)
            return

        msg = (
            f"Completed: {summary.processed} processed, "
            f"{summary.skipped} skipped, {summary.failed} failed."
        )
        self._log_panel.append_message(msg, color=AppColors.INFO)
        self._show_snack(msg, is_error=summary.failed > 0 and summary.processed == 0)

    def _show_snack(self, message: str, *, is_error: bool = False) -> None:
        self._page.show_dialog(
            ft.SnackBar(
                content=ft.Text(message, color=AppColors.TEXT_PRIMARY),
                bgcolor=AppColors.ERROR if is_error else AppColors.SURFACE_ALT,
            )
        )

    def _show_error_dialog(self, title: str, message: str) -> None:
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(title),
            content=ft.Text(message, selectable=True),
            actions=[
                ft.TextButton(
                    content="OK",
                    on_click=lambda _: self._page.pop_dialog(),
                )
            ],
        )
        self._page.show_dialog(dialog)
