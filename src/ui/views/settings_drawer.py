"""Slide-over Settings drawer with API key, dynamic model selector, and prompt editor."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import flet as ft

from src.core.config_manager import ChunkingConfig
from src.core.gemini_client import ModelInfo
from src.core.prompts import DEFAULT_SYSTEM_PROMPT, PARTY_INFO_PLACEHOLDER
from src.ui.theme import AppColors, safe_update


def _parse_bounded_int(raw: str | None, default: int, min_val: int, max_val: int) -> int:
    try:
        parsed = int((raw or "").strip())
    except ValueError:
        return default
    return max(min_val, min(max_val, parsed))


class SettingsDrawer(ft.NavigationDrawer):
    """Settings drawer for API credentials, Gemini model selection, and system prompt."""

    def __init__(
        self,
        *,
        on_save_settings: Callable[[str, str, str, bool, ChunkingConfig], Awaitable[None]],
        on_refresh_models: Callable[[str], Awaitable[None]],
        on_toggle_preview_models: Callable[[bool], None],
        on_close: Callable[[], Awaitable[None]],
    ) -> None:
        """Initialize the Settings drawer.

        Args:
            on_save_settings: Async callback receiving
                ``(api_key, model_id, system_prompt, show_preview_models, chunking)``.
            on_refresh_models: Async callback receiving the current API key to fetch models.
            on_toggle_preview_models: Callback invoked when preview/dated visibility toggles.
            on_close: Async callback invoked when the user closes the drawer.
        """
        self._on_save_settings = on_save_settings
        self._on_refresh_models = on_refresh_models
        self._on_toggle_preview_models = on_toggle_preview_models
        self._on_close = on_close
        self._has_loaded_models = False
        self._last_fetched_key = ""

        self._api_key_field = ft.TextField(
            label="Gemini API Key",
            hint_text="Paste your Google AI Studio API key",
            password=True,
            can_reveal_password=True,
            dense=True,
            on_change=self._handle_api_key_change,
            on_submit=self._handle_api_key_commit,
            on_blur=self._handle_api_key_commit,
        )
        self._refresh_spinner = ft.ProgressRing(width=18, height=18, visible=False)
        self._refresh_btn = ft.OutlinedButton(
            content="Load Models",
            icon=ft.Icons.REFRESH,
            tooltip="Fetch available Gemini models from API",
            on_click=self._handle_refresh_click,
        )
        self._model_dropdown = ft.Dropdown(
            label="Gemini Model",
            hint_text="Enter API key and click Load Models",
            width=410,
            menu_width=410,
            menu_height=320,
        )
        self._show_preview_checkbox = ft.Checkbox(
            label="Show preview & dated models",
            value=False,
            on_change=self._handle_preview_toggle,
        )
        self._status_text = ft.Text(
            "",
            size=12,
            color=AppColors.TEXT_MUTED,
        )

        self._chunking_checkbox = ft.Checkbox(
            label="Split long audio into chunks (Free Tier mode)",
            value=False,
            on_change=self._handle_chunking_toggle,
        )
        self._chunk_minutes_field = ft.TextField(
            label="Chunk (min)",
            value="60",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
        )
        self._overlap_seconds_field = ft.TextField(
            label="Overlap (sec)",
            value="60",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
        )
        self._delay_seconds_field = ft.TextField(
            label="Cooldown (sec)",
            value="65",
            keyboard_type=ft.KeyboardType.NUMBER,
            dense=True,
            expand=True,
        )
        self._chunking_params_row = ft.Row(
            controls=[
                self._chunk_minutes_field,
                self._overlap_seconds_field,
                self._delay_seconds_field,
            ],
            spacing=8,
            visible=False,
        )

        self._prompt_field = ft.TextField(
            label="System Prompt Template",
            value=DEFAULT_SYSTEM_PROMPT,
            multiline=True,
            min_lines=8,
            max_lines=14,
            text_size=12,
        )
        reset_prompt_btn = ft.TextButton(
            content="Reset to Default",
            icon=ft.Icons.RESTART_ALT,
            on_click=self._handle_reset_prompt,
        )

        advanced_tile = ft.ExpansionTile(
            title=ft.Text("Advanced Settings", weight=ft.FontWeight.W_600),
            subtitle=ft.Text("Free Tier chunking & custom system prompt", size=12),
            expanded=False,
            controls=[
                ft.Container(
                    content=ft.Column(
                        controls=[
                            self._chunking_checkbox,
                            ft.Text(
                                "Splits long audio at natural pauses with overlap, "
                                "cooldown pacing, and automatic checkpoint resume.",
                                size=11,
                                color=AppColors.TEXT_MUTED,
                            ),
                            self._chunking_params_row,
                            ft.Divider(color=AppColors.BORDER),
                            ft.Text(
                                f"Use {PARTY_INFO_PLACEHOLDER} to inject the active Party Roster.",
                                size=12,
                                color=AppColors.TEXT_MUTED,
                            ),
                            self._prompt_field,
                            ft.Row(
                                controls=[reset_prompt_btn],
                                alignment=ft.MainAxisAlignment.END,
                            ),
                        ],
                        spacing=8,
                    ),
                    padding=ft.Padding.only(top=8, bottom=8),
                )
            ],
        )

        save_btn = ft.FilledButton(
            content="Save Settings",
            icon=ft.Icons.SAVE,
            expand=True,
            on_click=self._handle_save_click,
        )
        close_btn = ft.IconButton(
            icon=ft.Icons.CLOSE,
            tooltip="Close settings",
            on_click=self._handle_close_click,
        )

        body = ft.Container(
            content=ft.Column(
                controls=[
                    ft.Row(
                        controls=[
                            ft.Text("Settings", size=20, weight=ft.FontWeight.W_700),
                            close_btn,
                        ],
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                    ),
                    ft.Divider(color=AppColors.BORDER),
                    self._api_key_field,
                    ft.Row(
                        controls=[self._refresh_btn, self._refresh_spinner],
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                        spacing=10,
                    ),
                    self._model_dropdown,
                    self._show_preview_checkbox,
                    self._status_text,
                    advanced_tile,
                    ft.Container(height=8),
                    ft.Row(controls=[save_btn]),
                ],
                spacing=14,
                tight=True,
            ),
            padding=ft.Padding.all(20),
        )

        super().__init__(
            controls=[body],
            width=450,
            bgcolor=AppColors.SURFACE,
        )

    @property
    def has_loaded_models(self) -> bool:
        """Return ``True`` when at least one model has been loaded from the API."""
        return self._has_loaded_models

    @property
    def show_preview_models(self) -> bool:
        """Return whether preview and dated model snapshots are currently enabled."""
        return bool(self._show_preview_checkbox.value)

    def get_chunking_config(self) -> ChunkingConfig:
        """Read and clamp current chunking inputs into a ``ChunkingConfig``."""
        return ChunkingConfig(
            enabled=bool(self._chunking_checkbox.value),
            chunk_duration_minutes=_parse_bounded_int(
                self._chunk_minutes_field.value,
                60,
                10,
                180,
            ),
            overlap_seconds=_parse_bounded_int(
                self._overlap_seconds_field.value,
                60,
                0,
                300,
            ),
            request_delay_seconds=_parse_bounded_int(
                self._delay_seconds_field.value,
                65,
                0,
                300,
            ),
        )

    def load_values(
        self,
        *,
        api_key: str,
        selected_model: str,
        system_prompt: str,
        show_preview_models: bool = False,
        chunking: ChunkingConfig | None = None,
    ) -> None:
        """Populate drawer inputs from persisted configuration.

        Args:
            api_key: Saved Gemini API key.
            selected_model: Saved Gemini model identifier.
            system_prompt: Saved prompt template.
            show_preview_models: Whether preview and dated snapshots are shown.
            chunking: Saved chunking and pacing configuration.
        """
        self._api_key_field.value = api_key
        if api_key.strip() != self._last_fetched_key:
            self._has_loaded_models = False
        if selected_model and not any(
            opt.key == selected_model for opt in self._model_dropdown.options
        ):
            self._model_dropdown.options.append(
                ft.dropdown.Option(key=selected_model, text=selected_model)
            )
        self._model_dropdown.value = selected_model or None
        self._show_preview_checkbox.value = show_preview_models
        self._prompt_field.value = system_prompt or DEFAULT_SYSTEM_PROMPT

        cfg = chunking or ChunkingConfig()
        self._chunking_checkbox.value = cfg.enabled
        self._chunk_minutes_field.value = str(cfg.chunk_duration_minutes)
        self._overlap_seconds_field.value = str(cfg.overlap_seconds)
        self._delay_seconds_field.value = str(cfg.request_delay_seconds)
        self._chunking_params_row.visible = cfg.enabled

        safe_update(self)

    def set_models(self, models: list[ModelInfo], preferred_model: str = "") -> None:
        """Populate the model dropdown with models fetched from Gemini API.

        Args:
            models: Filtered list of ``generateContent`` models.
            preferred_model: Existing selection to preserve when available.
        """
        self._model_dropdown.options = [
            ft.dropdown.Option(
                key=model.id,
                text=f"{model.display_name} ({model.id})"
                if model.display_name != model.id
                else model.id,
            )
            for model in models
        ]
        available_ids = {model.id for model in models}
        current = preferred_model or (self._model_dropdown.value or "")
        if current in available_ids:
            self._model_dropdown.value = current
        elif models:
            self._model_dropdown.value = models[0].id
        else:
            self._model_dropdown.value = None

        self._has_loaded_models = bool(models)
        safe_update(self._model_dropdown)
        safe_update(self)

    def set_loading_models(
        self,
        loading: bool,
        status: str = "",
        *,
        is_error: bool = False,
    ) -> None:
        """Toggle spinner and feedback message while fetching models.

        Args:
            loading: Whether a network fetch is in progress.
            status: Optional status or error message to show beneath the dropdown.
            is_error: Whether to render ``status`` in the error color.
        """
        if is_error:
            self._has_loaded_models = False
        self._refresh_spinner.visible = loading
        self._refresh_btn.disabled = loading
        self._status_text.value = status
        self._status_text.color = AppColors.ERROR if is_error else AppColors.TEXT_MUTED
        safe_update(self)

    def _handle_api_key_change(self) -> None:
        cleaned_key = (self._api_key_field.value or "").strip()
        if cleaned_key != self._last_fetched_key:
            self._has_loaded_models = False

    async def _handle_api_key_commit(self) -> None:
        cleaned_key = (self._api_key_field.value or "").strip()
        if not cleaned_key:
            return
        if cleaned_key != self._last_fetched_key or not self._has_loaded_models:
            self._last_fetched_key = cleaned_key
            await self._on_refresh_models(cleaned_key)

    async def _handle_refresh_click(self) -> None:
        api_key = (self._api_key_field.value or "").strip()
        if api_key:
            self._last_fetched_key = api_key
        await self._on_refresh_models(api_key)

    def _handle_preview_toggle(self) -> None:
        self._on_toggle_preview_models(bool(self._show_preview_checkbox.value))

    def _handle_chunking_toggle(self) -> None:
        self._chunking_params_row.visible = bool(self._chunking_checkbox.value)
        safe_update(self._chunking_params_row)
        safe_update(self)

    async def _handle_save_click(self) -> None:
        api_key = (self._api_key_field.value or "").strip()
        model_id = (self._model_dropdown.value or "").strip()
        prompt = self._prompt_field.value or DEFAULT_SYSTEM_PROMPT
        show_preview = bool(self._show_preview_checkbox.value)
        chunking = self.get_chunking_config()
        await self._on_save_settings(api_key, model_id, prompt, show_preview, chunking)

    async def _handle_close_click(self) -> None:
        await self._on_close()

    def _handle_reset_prompt(self) -> None:
        self._prompt_field.value = DEFAULT_SYSTEM_PROMPT
        self._status_text.value = "Prompt reset to default (click Save Settings to persist)."
        self._status_text.color = AppColors.INFO
        safe_update(self)
