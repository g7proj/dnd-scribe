"""Thread-safe Python-to-JavaScript bridge for the pywebview desktop UI."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from pathlib import Path
from typing import Any, TypeVar

import webview

from src.core.audio_converter import SUPPORTED_AUDIO_EXTENSIONS, AudioConverter
from src.core.config_manager import (
    PHASE1_THINKING_MODES,
    PHASE2_THINKING_MODES,
    QUALITY_PRESETS,
    SUPPORTED_OUTPUT_LANGUAGES,
    AppConfig,
    CampaignPreset,
    ChunkingConfig,
    ConfigManager,
    PartyMember,
    SecretRedactingFilter,
)
from src.core.exceptions import AuthenticationError, DnDScribeError, RateLimitError
from src.core.gemini_client import GeminiClient, ModelInfo, filter_transcription_models
from src.core.notes_tools import (
    extract_glossary_suggestions,
    merge_glossary_terms,
    replace_in_notes_file,
    split_notes_sections,
)
from src.core.os_utils import (
    open_external_url,
    open_path_in_default_app,
    reveal_in_file_manager,
    send_desktop_notification,
)
from src.core.pipeline import (
    BatchSummary,
    PipelineStage,
    ProgressCallback,
    ProgressEvent,
    TranscriptionPipeline,
    get_output_markdown_path,
)
from src.core.pipeline import (
    discard_checkpoint as discard_pipeline_checkpoint,
)
from src.core.preflight import PreflightReport, inspect_input_target
from src.core.pricing import estimate_actual_cost
from src.core.prompts import DEFAULT_CHUNK_PROMPT, DEFAULT_SUMMARY_PROMPT

logger = logging.getLogger(__name__)
_T = TypeVar("_T")


def _parse_bounded_int(value: Any, default: int, min_val: int, max_val: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return max(min_val, min(max_val, parsed))


def _coerce_members(raw_members: list[dict[str, Any]]) -> list[PartyMember]:
    members: list[PartyMember] = []
    for item in raw_members:
        player = str(item.get("player_name", "")).strip()
        if not player:
            continue
        members.append(
            PartyMember(
                player_name=player,
                character_name=str(item.get("character_name", "")).strip(),
                is_dm=bool(item.get("is_dm", False)),
            )
        )
    return members


def _coerce_chunking(raw: dict[str, Any] | None, fallback: ChunkingConfig) -> ChunkingConfig:
    if not raw:
        return fallback
    return ChunkingConfig(
        enabled=bool(raw.get("enabled", fallback.enabled)),
        is_free_tier=bool(raw.get("is_free_tier", fallback.is_free_tier)),
        chunk_duration_minutes=_parse_bounded_int(
            raw.get("chunk_duration_minutes"),
            fallback.chunk_duration_minutes,
            10,
            180,
        ),
        overlap_seconds=_parse_bounded_int(
            raw.get("overlap_seconds"),
            fallback.overlap_seconds,
            0,
            300,
        ),
        request_delay_seconds=_parse_bounded_int(
            raw.get("request_delay_seconds"),
            fallback.request_delay_seconds,
            0,
            300,
        ),
    )


class DesktopBridge:
    """Exposes typed JSON actions to the web UI and pushes async pipeline events."""

    def __init__(
        self,
        *,
        config_manager: ConfigManager | None = None,
        audio_converter: AudioConverter | None = None,
        gemini_client_factory: Callable[[str], GeminiClient] | None = None,
        checkpoint_dir: Path | None = None,
        audio_cache_dir: Path | None = None,
    ) -> None:
        """Initialize the desktop bridge and its background asyncio event loop.

        Args:
            config_manager: Optional configuration persistence manager override.
            audio_converter: Optional audio converter override (useful in tests).
            gemini_client_factory: Optional factory constructing ``GeminiClient``.
            checkpoint_dir: Optional checkpoint directory override (useful in tests).
            audio_cache_dir: Optional converted MP3 cache directory override.
        """
        self._window: webview.Window | None = None
        self._config_manager = config_manager or ConfigManager()
        self._audio_converter = audio_converter or AudioConverter()
        self._gemini_client_factory = gemini_client_factory or (
            lambda key: GeminiClient(key)
        )
        self._checkpoint_dir = checkpoint_dir
        self._audio_cache_dir = audio_cache_dir

        self._config = AppConfig()
        self._input_lock = threading.RLock()
        self._input_mode: str = "file"
        self._selected_input_path: Path | None = None
        self._last_preflight: PreflightReport | None = None
        self._all_fetched_models: list[ModelInfo] = []
        self._cancel_event: asyncio.Event | None = None
        self._is_running: bool = False
        self._completed_outputs: list[str] = []
        self._output_usage: dict[str, dict[str, Any]] = {}
        self._output_costs: dict[str, dict[str, Any]] = {}

        self._secret_filter = SecretRedactingFilter()
        logging.getLogger().addFilter(self._secret_filter)

        self._loop = asyncio.new_event_loop()
        self._loop_thread = threading.Thread(
            target=self._run_loop,
            name="dnd-scribe-async-loop",
            daemon=True,
        )
        self._loop_thread.start()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self._loop)
        self._loop.run_forever()

    def _run_coro(self, coro: Any) -> Any:
        future: Future[Any] = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result()

    def set_window(self, window: webview.Window) -> None:
        """Attach the active ``pywebview.Window`` used for dialogs and JS events."""
        self._window = window

    def shutdown(self) -> None:
        """Cancel any active pipeline run and stop the background asyncio thread."""
        if self._cancel_event is not None:
            self._loop.call_soon_threadsafe(self._cancel_event.set)
        if self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._loop_thread.is_alive():
            self._loop_thread.join(timeout=2.0)

    def _emit_js(self, event_name: str, payload: dict[str, Any]) -> None:
        if self._window is None:
            return
        message = json.dumps({"type": event_name, "payload": payload})
        script = f"window.dndScribe && window.dndScribe.onEvent({message});"
        try:
            self._window.evaluate_js(script)
        except Exception as exc:
            logger.debug("Failed to dispatch JS event '%s': %s", event_name, exc)

    def _get_selected_model_info(self, model_id: str | None = None) -> ModelInfo | None:
        target = (model_id or self._config.selected_model).strip()
        if not target:
            return None
        for model in self._all_fetched_models:
            if model.id == target:
                return model
        return None

    async def _ensure_selected_model_info(self) -> ModelInfo | None:
        cached = self._get_selected_model_info()
        if cached is not None:
            return cached
        if not self._config.api_key or not self._config.selected_model:
            return None
        try:
            client = self._gemini_client_factory(self._config.api_key)
            fetched = await client.get_model_info(self._config.selected_model)
            if fetched is not None:
                self._all_fetched_models = [fetched]
            return fetched
        except Exception as exc:
            logger.debug("Unable to fetch model metadata on demand: %s", exc)
            return None

    def _serialize_config_state(self) -> dict[str, Any]:
        active_members = self._config_manager.get_active_members(self._config)
        active_glossary = self._config_manager.get_active_glossary(self._config)
        selected_info = self._get_selected_model_info()
        return {
            "api_key": self._config.api_key,
            "selected_model": self._config.selected_model,
            "summary_model": self._config.summary_model,
            "selected_model_info": (
                selected_info.model_dump(mode="json") if selected_info else None
            ),
            "show_preview_models": self._config.show_preview_models,
            "output_language": self._config.output_language,
            "ui_language": self._config.ui_language,
            "theme": self._config.theme,
            "notify_on_complete": self._config.notify_on_complete,
            "sound_on_complete": self._config.sound_on_complete,
            "supported_languages": [
                {"id": code, "label": label} for code, label in SUPPORTED_OUTPUT_LANGUAGES
            ],
            "overwrite_existing": self._config.overwrite_existing,
            "phase1_thinking_mode": self._config.phase1_thinking_mode,
            "phase2_thinking_mode": self._config.phase2_thinking_mode,
            "trim_silence": self._config.trim_silence,
            "chunk_prompt": self._config.chunk_prompt,
            "default_chunk_prompt": DEFAULT_CHUNK_PROMPT,
            "summary_prompt": self._config.summary_prompt,
            "default_summary_prompt": DEFAULT_SUMMARY_PROMPT,
            "chunking": self._config.chunking_config.model_dump(mode="json"),
            "active_preset": self._config.active_preset,
            "presets": [p.model_dump(mode="json") for p in self._config.presets],
            "members": [m.model_dump(mode="json") for m in active_members],
            "glossary": active_glossary,
            "input_mode": self._input_mode,
            "selected_input_path": (
                str(self._selected_input_path) if self._selected_input_path else ""
            ),
            "preflight": (
                self._last_preflight.model_dump(mode="json") if self._last_preflight else None
            ),
            "is_running": self._is_running,
            "completed_outputs": list(self._completed_outputs),
            "output_usage": dict(self._output_usage),
            "output_costs": dict(self._output_costs),
        }

    def _build_filtered_models_payload(
        self,
        *,
        include_preview: bool,
    ) -> dict[str, Any]:
        visible = filter_transcription_models(
            self._all_fetched_models,
            include_preview_and_dated=include_preview,
        )
        all_compatible = filter_transcription_models(
            self._all_fetched_models,
            include_preview_and_dated=True,
        )
        hidden_count = max(0, len(all_compatible) - len(visible))

        if visible:
            if not include_preview and hidden_count > 0:
                status = (
                    f"Showing {len(visible)} Gemini 4+ models "
                    f"({hidden_count} preview/dated hidden)."
                )
            else:
                status = f"Showing {len(visible)} Gemini 4+ models."
            is_error = False
        elif not include_preview and hidden_count > 0:
            status = (
                f"No stable Gemini 4+ models found ({hidden_count} preview/dated "
                "available — enable 'Show preview & dated models')."
            )
            is_error = False
        else:
            status = "No compatible Gemini 4+ models were returned for this key."
            is_error = True

        return {
            "ok": True,
            "models": [m.model_dump(mode="json") for m in visible],
            "hidden_preview_count": hidden_count,
            "status": status,
            "is_error": is_error,
        }

    # --- Public JS API methods ---

    def get_initial_state(self) -> dict[str, Any]:
        """Load configuration from disk and return initial UI state."""
        load_error: str | None = None
        try:
            self._config = self._config_manager.load()
        except DnDScribeError as exc:
            load_error = exc.user_message
            self._config = AppConfig()

        if self._config.api_key:
            self._secret_filter.set_secret(self._config.api_key)

        state = self._serialize_config_state()
        state["load_error"] = load_error
        return state

    def refresh_models(self, api_key: str, show_preview: bool) -> dict[str, Any]:
        """Fetch Gemini 4+ models and token limits from the Google Gemini API."""
        cleaned_key = api_key.strip()
        if not cleaned_key:
            return {
                "ok": False,
                "models": [],
                "status": "Enter an API key first to load Gemini models.",
                "is_error": True,
            }

        self._secret_filter.set_secret(cleaned_key)
        try:
            client = self._gemini_client_factory(cleaned_key)
            models = self._run_coro(client.list_generate_content_models())
        except DnDScribeError as exc:
            return {
                "ok": False,
                "models": [],
                "status": exc.user_message,
                "is_error": True,
            }
        except Exception as exc:
            logger.exception("Unexpected error fetching Gemini models")
            return {
                "ok": False,
                "models": [],
                "status": f"Unable to fetch models: {exc}",
                "is_error": True,
            }

        self._all_fetched_models = list(models)
        return self._build_filtered_models_payload(include_preview=show_preview)

    def set_show_preview_models(self, show_preview: bool) -> dict[str, Any]:
        """Re-filter cached Gemini models immediately when the preview toggle changes."""
        if not self._all_fetched_models:
            return {"ok": True, "models": [], "status": "", "is_error": False}
        return self._build_filtered_models_payload(include_preview=bool(show_preview))

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist API key, model, output language, tier, chunking, and prompt settings."""
        cleaned_key = str(payload.get("api_key", "")).strip()
        cleaned_model = str(payload.get("selected_model", "")).strip()
        cleaned_summary_model = str(payload.get("summary_model", "")).strip()
        show_preview = bool(payload.get("show_preview_models", False))
        output_language = str(payload.get("output_language", "auto")).strip() or "auto"
        ui_language = (
            "it"
            if str(payload.get("ui_language", self._config.ui_language)).strip().lower() == "it"
            else "en"
        )
        notify_on_complete = bool(
            payload.get("notify_on_complete", self._config.notify_on_complete)
        )
        sound_on_complete = bool(
            payload.get("sound_on_complete", self._config.sound_on_complete)
        )
        raw_chunk_prompt = str(payload.get("chunk_prompt", "") or "")
        raw_summary_prompt = str(payload.get("summary_prompt", "") or "")
        chunk_prompt = (
            raw_chunk_prompt if raw_chunk_prompt.strip() else DEFAULT_CHUNK_PROMPT
        )
        summary_prompt = (
            raw_summary_prompt if raw_summary_prompt.strip() else DEFAULT_SUMMARY_PROMPT
        )
        raw_p1_thinking = str(payload.get("phase1_thinking_mode", "low")).strip().lower()
        phase1_thinking = raw_p1_thinking if raw_p1_thinking in PHASE1_THINKING_MODES else "low"
        raw_p2_thinking = str(payload.get("phase2_thinking_mode", "default")).strip().lower()
        phase2_thinking = (
            raw_p2_thinking if raw_p2_thinking in PHASE2_THINKING_MODES else "default"
        )
        trim_silence = bool(payload.get("trim_silence", self._config.trim_silence))
        chunking = _coerce_chunking(payload.get("chunking"), self._config.chunking_config)
        key_changed = cleaned_key != self._config.api_key
        skip_model_refresh = bool(payload.get("skip_model_refresh", False))

        updated = self._config.model_copy(
            update={
                "api_key": cleaned_key,
                "selected_model": cleaned_model,
                "summary_model": cleaned_summary_model,
                "show_preview_models": show_preview,
                "output_language": output_language,
                "ui_language": ui_language,
                "notify_on_complete": notify_on_complete,
                "sound_on_complete": sound_on_complete,
                "phase1_thinking_mode": phase1_thinking,
                "phase2_thinking_mode": phase2_thinking,
                "trim_silence": trim_silence,
                "chunk_prompt": chunk_prompt,
                "summary_prompt": summary_prompt,
                "enable_chunking": chunking.enabled,
                "is_free_tier": chunking.is_free_tier,
                "chunk_duration_minutes": chunking.chunk_duration_minutes,
                "chunk_overlap_seconds": chunking.overlap_seconds,
                "request_delay_seconds": chunking.request_delay_seconds,
            }
        )
        preflight_fields = (
            "selected_model",
            "summary_model",
            "output_language",
            "trim_silence",
            "enable_chunking",
            "is_free_tier",
            "chunk_duration_minutes",
            "chunk_overlap_seconds",
            "request_delay_seconds",
        )
        preflight_affected = any(
            getattr(self._config, field) != getattr(updated, field)
            for field in preflight_fields
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}

        self._config = updated
        if cleaned_key:
            self._secret_filter.set_secret(cleaned_key)

        models_payload: dict[str, Any] | None = None
        keep_open = False
        if (
            not skip_model_refresh
            and cleaned_key
            and (not cleaned_model or not self._all_fetched_models or key_changed)
        ):
            models_payload = self.refresh_models(cleaned_key, show_preview)
            if not cleaned_model and models_payload.get("models"):
                keep_open = True

        if self._selected_input_path is not None and preflight_affected:
            self.refresh_preflight()

        return {
            "ok": True,
            "keep_open": keep_open,
            "models_result": models_payload,
            "state": self._serialize_config_state(),
        }

    def set_output_language(self, language: str) -> dict[str, Any]:
        """Persist a quick output language change from the main Transcribe view."""
        cleaned = language.strip() or "auto"
        updated = self._config.model_copy(update={"output_language": cleaned})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "output_language": cleaned}

    def set_theme(self, theme: str) -> dict[str, Any]:
        """Persist the selected UI theme ('light' or 'dark')."""
        normalized = "light" if theme.strip().lower() == "light" else "dark"
        updated = self._config.model_copy(update={"theme": normalized})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "theme": normalized}

    def set_ui_language(self, language: str) -> dict[str, Any]:
        """Persist the selected UI localization code ('en' or 'it')."""
        normalized = "it" if language.strip().lower() == "it" else "en"
        updated = self._config.model_copy(update={"ui_language": normalized})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "ui_language": normalized}

    def set_notifications(
        self,
        notify_on_complete: bool,
        sound_on_complete: bool,
    ) -> dict[str, Any]:
        """Persist desktop notification and completion chime preferences."""
        updated = self._config.model_copy(
            update={
                "notify_on_complete": bool(notify_on_complete),
                "sound_on_complete": bool(sound_on_complete),
            }
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {
            "ok": True,
            "notify_on_complete": updated.notify_on_complete,
            "sound_on_complete": updated.sound_on_complete,
        }

    def apply_quality_preset(self, preset_id: str) -> dict[str, Any]:
        """Apply a predefined quality preset and refresh pre-flight estimates."""
        key = preset_id.strip().lower()
        preset_updates = QUALITY_PRESETS.get(key)
        if preset_updates is None:
            return {"ok": False, "error": f"Unknown quality preset: {preset_id}"}

        updated = self._config.model_copy(update=dict(preset_updates))
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        if self._selected_input_path is not None:
            self.refresh_preflight()
        return {
            "ok": True,
            "preset_id": key,
            "state": self._serialize_config_state(),
        }

    def set_api_plan(self, is_free_tier: bool) -> dict[str, Any]:
        """Persist the selected API plan ('Free Tier' vs 'Paid Tier') immediately."""
        flag = bool(is_free_tier)
        updated = self._config.model_copy(update={"is_free_tier": flag})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        if flag:
            self._output_costs = {}
        preflight = self.refresh_preflight() if self._selected_input_path else None
        return {
            "ok": True,
            "is_free_tier": flag,
            "preflight": preflight.get("preflight") if preflight else None,
        }

    def set_overwrite_existing(self, overwrite: bool) -> dict[str, Any]:
        """Toggle batch overwrite behavior and immediately refresh the pre-flight queue."""
        updated = self._config.model_copy(update={"overwrite_existing": bool(overwrite)})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        preflight = self.refresh_preflight() if self._selected_input_path else None
        return {
            "ok": True,
            "overwrite_existing": updated.overwrite_existing,
            "preflight": preflight.get("preflight") if preflight else None,
        }

    def enable_chunking_quick(self) -> dict[str, Any]:
        """Enable Free Tier chunking with one click and refresh pre-flight estimates."""
        updated = self._config.model_copy(update={"enable_chunking": True})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        if self._selected_input_path is not None:
            self.refresh_preflight()
        return {"ok": True, "state": self._serialize_config_state()}

    @staticmethod
    def _update_active_preset(config: AppConfig, **fields: Any) -> AppConfig:
        if not config.active_preset:
            return config
        for idx, preset in enumerate(config.presets):
            if preset.name.casefold() == config.active_preset.casefold():
                presets_copy = list(config.presets)
                presets_copy[idx] = preset.model_copy(update=fields)
                return config.model_copy(update={"presets": presets_copy})
        return config

    def set_working_roster(self, raw_members: list[dict[str, Any]]) -> dict[str, Any]:
        """Persist working party roster changes locally."""
        members = _coerce_members(raw_members)
        updated = self._update_active_preset(
            self._config.model_copy(update={"working_roster": members}),
            members=members,
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "members": [m.model_dump(mode="json") for m in members]}

    def set_working_glossary(self, glossary: str) -> dict[str, Any]:
        """Persist canonical campaign glossary changes locally."""
        cleaned = glossary.strip()
        updated = self._update_active_preset(
            self._config.model_copy(update={"working_glossary": cleaned}),
            glossary=cleaned,
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "glossary": cleaned}

    def select_preset(self, preset_name: str) -> dict[str, Any]:
        """Switch the active campaign preset and return its roster and glossary."""
        target = preset_name.strip() or None
        updated = self._config.model_copy(update={"active_preset": target})
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        members = self._config_manager.get_active_members(updated)
        glossary = self._config_manager.get_active_glossary(updated)
        return {
            "ok": True,
            "active_preset": updated.active_preset,
            "members": [m.model_dump(mode="json") for m in members],
            "glossary": glossary,
        }

    def save_preset(
        self,
        preset_name: str,
        raw_members: list[dict[str, Any]],
        glossary: str = "",
    ) -> dict[str, Any]:
        """Create or update a named campaign preset."""
        cleaned = preset_name.strip()
        if not cleaned:
            return {"ok": False, "error": "Enter a campaign preset name before saving."}

        members = _coerce_members(raw_members)
        cleaned_glossary = glossary.strip()
        preset = CampaignPreset(name=cleaned, members=members, glossary=cleaned_glossary)
        updated = self._config_manager.upsert_preset(self._config, preset)
        updated = updated.model_copy(
            update={"working_roster": members, "working_glossary": cleaned_glossary}
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {
            "ok": True,
            "active_preset": updated.active_preset,
            "presets": [p.model_dump(mode="json") for p in updated.presets],
            "members": [m.model_dump(mode="json") for m in members],
            "glossary": cleaned_glossary,
        }

    def delete_preset(self, preset_name: str) -> dict[str, Any]:
        """Delete a named campaign preset."""
        cleaned = preset_name.strip()
        if not cleaned:
            return {"ok": False, "error": "No preset selected to delete."}

        updated = self._config_manager.delete_preset(self._config, cleaned)
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        members = self._config_manager.get_active_members(updated)
        glossary = self._config_manager.get_active_glossary(updated)
        return {
            "ok": True,
            "active_preset": updated.active_preset,
            "presets": [p.model_dump(mode="json") for p in updated.presets],
            "members": [m.model_dump(mode="json") for m in members],
            "glossary": glossary,
        }

    def clear_input(self) -> dict[str, Any]:
        """Clear the selected input path and pre-flight report when idle."""
        with self._input_lock:
            if self._is_running:
                return {
                    "ok": False,
                    "error_code": "run_in_progress",
                    "error": "Cannot change input while a transcription is running.",
                }
            self._input_mode = "file"
            self._selected_input_path = None
            self._last_preflight = None
            return {
                "ok": True,
                "input_mode": "file",
                "selected_input_path": "",
                "preflight": None,
            }

    def set_input_mode(self, mode: str) -> dict[str, Any]:
        """Switch between ``'file'`` and ``'folder'`` and clear stale selection."""
        normalized = "folder" if mode == "folder" else "file"
        with self._input_lock:
            self._input_mode = normalized
            self._selected_input_path = None
            self._last_preflight = None
            return {
                "ok": True,
                "input_mode": self._input_mode,
                "selected_input_path": "",
                "preflight": None,
            }

    def select_input_path(
        self,
        path_str: str,
        *,
        emit_event: bool = False,
    ) -> dict[str, Any]:
        """Validate an audio file or session folder, auto-detect mode, and run pre-flight.

        Args:
            path_str: Local filesystem path selected via dialog or drag-and-drop.
            emit_event: When ``True``, emit ``input_selected`` or ``input_error`` to JS.

        Returns:
            Result payload with ``ok``, ``input_mode``, ``selected_input_path``,
            ``existing_notes_path``, and ``preflight`` (or ``error_code`` / ``error``).
        """
        err: dict[str, Any] | None = None
        normalized = "file"
        chosen: Path | None = None

        with self._input_lock:
            if self._is_running:
                err = {
                    "ok": False,
                    "error_code": "run_in_progress",
                    "error": "Cannot change input while a transcription is running.",
                }
            else:
                cleaned = path_str.strip()
                if not cleaned:
                    err = {
                        "ok": False,
                        "error_code": "path_not_found",
                        "error": "Selected path does not exist: (empty)",
                    }
                else:
                    candidate_path = Path(cleaned)
                    if not candidate_path.exists():
                        err = {
                            "ok": False,
                            "error_code": "path_not_found",
                            "error": f"Selected path does not exist: {cleaned}",
                        }
                    elif candidate_path.is_dir():
                        normalized = "folder"
                        chosen = candidate_path
                    elif candidate_path.is_file():
                        if candidate_path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
                            supported = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
                            err = {
                                "ok": False,
                                "error_code": "unsupported_format",
                                "error": (
                                    f"Unsupported audio format '{candidate_path.suffix}'. "
                                    f"Supported formats: {supported}."
                                ),
                            }
                        else:
                            normalized = "file"
                            chosen = candidate_path
                    else:
                        err = {
                            "ok": False,
                            "error_code": "path_not_found",
                            "error": f"Invalid input path: {cleaned}",
                        }

                if err is None and chosen is not None:
                    self._input_mode = normalized
                    self._selected_input_path = chosen
                    remember_dir = str(chosen.parent if normalized == "file" else chosen)
                    updated = self._config.model_copy(update={"last_input_dir": remember_dir})
                    try:
                        self._config_manager.save(updated)
                        self._config = updated
                    except DnDScribeError:
                        pass

        if err is not None:
            if emit_event:
                self._emit_js("input_error", err)
            return err

        assert chosen is not None
        if emit_event:
            self._emit_js(
                "input_loading",
                {
                    "path": str(chosen),
                    "file_name": chosen.name,
                    "input_mode": normalized,
                },
            )

        preflight_res = self.refresh_preflight()
        existing_notes_path: str | None = None
        if normalized == "file":
            candidate = get_output_markdown_path(chosen)
            if candidate.is_file():
                existing_notes_path = str(candidate)

        payload: dict[str, Any] = {
            "ok": preflight_res.get("ok", True),
            "cancelled": False,
            "input_mode": normalized,
            "selected_input_path": str(chosen),
            "existing_notes_path": existing_notes_path,
            "preflight": preflight_res.get("preflight"),
            "error": preflight_res.get("error"),
        }
        if emit_event:
            event_name = "input_selected" if payload["ok"] else "input_error"
            self._emit_js(event_name, payload)
        return payload

    def browse_input(self, mode: str) -> dict[str, Any]:
        """Open a native OS file or folder dialog and run pre-flight inspection."""
        if self._window is None:
            return {"ok": False, "error": "Application window is not initialized."}
        if self._is_running:
            return {
                "ok": False,
                "error_code": "run_in_progress",
                "error": "Cannot change input while a transcription is running.",
            }

        normalized = "folder" if mode == "folder" else "file"
        initial_dir = self._config.last_input_dir or ""

        if normalized == "file":
            exts = ";".join(f"*{ext}" for ext in sorted(SUPPORTED_AUDIO_EXTENSIONS))
            selection = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                directory=initial_dir,
                allow_multiple=False,
                file_types=(f"Audio Files ({exts})", "All Files (*.*)"),
            )
        else:
            selection = self._window.create_file_dialog(
                webview.FileDialog.FOLDER,
                directory=initial_dir,
            )

        if not selection:
            return {"ok": True, "cancelled": True}

        return self.select_input_path(selection[0], emit_event=False)

    async def _refresh_preflight_async(self) -> dict[str, Any]:
        """Run pre-flight discovery, duration probing, and checkpoint checks asynchronously."""
        with self._input_lock:
            target_path = self._selected_input_path
            if target_path is None:
                self._last_preflight = None
                return {"ok": True, "preflight": None}

        try:
            model_info = await self._ensure_selected_model_info()
            report = await inspect_input_target(
                target_path,
                overwrite_existing=self._config.overwrite_existing,
                chunking=self._config.chunking_config,
                model_info=model_info,
                audio_converter=self._audio_converter,
                model_id=self._config.selected_model,
                output_language=self._config.output_language,
                trim_silence=self._config.trim_silence,
                summary_model_id=self._config.summary_model,
                checkpoint_dir=self._checkpoint_dir,
            )
        except DnDScribeError as exc:
            with self._input_lock:
                if self._selected_input_path == target_path:
                    self._last_preflight = None
            return {"ok": False, "preflight": None, "error": exc.user_message}

        with self._input_lock:
            if self._selected_input_path == target_path:
                self._last_preflight = report
        return {
            "ok": True,
            "preflight": report.model_dump(mode="json"),
            "selected_model_info": (
                model_info.model_dump(mode="json") if model_info else None
            ),
        }

    def refresh_preflight(self) -> dict[str, Any]:
        """Run pre-flight discovery, duration probing, and Gemini API token checks."""
        return dict(self._run_coro(self._refresh_preflight_async()))

    def discard_checkpoint(self, audio_path_str: str) -> dict[str, Any]:
        """Delete a saved chunk checkpoint for ``audio_path_str`` and refresh pre-flight."""
        if self._is_running:
            return {
                "ok": False,
                "error": "Cannot discard checkpoint while a transcription is in progress.",
            }
        cleaned = audio_path_str.strip()
        if not cleaned:
            return {"ok": False, "error": "No audio file path provided."}

        deleted = discard_pipeline_checkpoint(
            Path(cleaned),
            model=self._config.selected_model,
            chunking=self._config.chunking_config,
            output_language=self._config.output_language,
            trim_silence=self._config.trim_silence,
            checkpoint_dir=self._checkpoint_dir,
        )
        refreshed = self.refresh_preflight()
        return {
            "ok": True,
            "deleted": deleted,
            "preflight": refreshed.get("preflight"),
        }

    def start_transcription(
        self,
        raw_members: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Validate configuration and launch asynchronous session transcription."""
        if self._is_running:
            return {"ok": False, "error": "A transcription run is already in progress."}

        if not self._config.api_key:
            return {
                "ok": False,
                "error": "Please enter and save your Gemini API key in Settings first.",
                "navigate": "settings",
            }
        if not self._config.selected_model:
            return {
                "ok": False,
                "error": "Please select a Gemini model in Settings before starting.",
                "navigate": "settings",
            }
        if self._selected_input_path is None:
            label = "audio file" if self._input_mode == "file" else "session folder"
            return {"ok": False, "error": f"Please select a {label} first."}

        members = (
            _coerce_members(raw_members)
            if raw_members is not None
            else self._config_manager.get_active_members(self._config)
        )
        target_path = self._selected_input_path
        self._cancel_event = asyncio.Event()
        self._is_running = True
        self._completed_outputs = []

        asyncio.run_coroutine_threadsafe(
            self._run_pipeline_async(target_path, members),
            self._loop,
        )
        return {"ok": True}

    def cancel_transcription(self) -> dict[str, Any]:
        """Signal graceful cancellation to the active transcription task."""
        if self._cancel_event is not None:
            self._loop.call_soon_threadsafe(self._cancel_event.set)
            self._emit_js(
                "log",
                {
                    "message": "Cancellation requested; finishing cleanup safely...",
                    "level": "warning",
                },
            )
        return {"ok": True}

    def regenerate_summary(
        self,
        notes_path_str: str,
        raw_members: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Re-run only Phase 2 summary generation on an existing ``*_notes.md`` file."""
        if self._is_running:
            return {"ok": False, "error": "A transcription run is already in progress."}
        if not self._config.api_key:
            return {
                "ok": False,
                "error": "Please enter and save your Gemini API key in Settings first.",
                "navigate": "settings",
            }
        target_model = self._config.summary_model or self._config.selected_model
        if not target_model:
            return {
                "ok": False,
                "error": "Please select a Gemini model in Settings before starting.",
                "navigate": "settings",
            }

        notes_path = Path(notes_path_str)
        if not notes_path.is_file():
            return {"ok": False, "error": f"Notes file not found: {notes_path.name}"}

        members = (
            _coerce_members(raw_members)
            if raw_members is not None
            else self._config_manager.get_active_members(self._config)
        )
        self._cancel_event = asyncio.Event()
        self._is_running = True
        asyncio.run_coroutine_threadsafe(
            self._run_regenerate_summary_async(notes_path, members),
            self._loop,
        )
        return {"ok": True}

    async def _execute_background_task(
        self,
        worker: Callable[[TranscriptionPipeline, ProgressCallback], Awaitable[BatchSummary]],
        *,
        cost_model_id: str | None = None,
    ) -> None:
        def on_progress(event: ProgressEvent) -> None:
            self._emit_js("progress", event.model_dump(mode="json"))

        try:
            client = self._gemini_client_factory(self._config.api_key)
            pipeline = TranscriptionPipeline(
                gemini_client=client,
                audio_converter=self._audio_converter,
                checkpoint_dir=self._checkpoint_dir,
                audio_cache_dir=self._audio_cache_dir,
            )
            summary = await worker(pipeline, on_progress)
            self._completed_outputs = [
                str(r.output_path)
                for r in summary.results
                if r.output_path is not None and not r.error and r.output_path.exists()
            ]
            self._output_usage = {
                str(r.output_path): r.usage.model_dump(mode="json")
                for r in summary.results
                if r.output_path is not None and not r.error and r.output_path.exists()
            }
            if self._config.is_free_tier:
                self._output_costs = {}
            else:
                effective_model = (cost_model_id or self._config.selected_model).strip()
                costs: dict[str, dict[str, Any]] = {}
                for result in summary.results:
                    if (
                        result.output_path is not None
                        and not result.error
                        and result.output_path.exists()
                    ):
                        estimate = estimate_actual_cost(
                            result.usage,
                            model_id=effective_model,
                            is_free_tier=False,
                        )
                        if estimate is not None:
                            costs[str(result.output_path)] = estimate.model_dump(mode="json")
                self._output_costs = costs

            refreshed_preflight: dict[str, Any] | None = None
            with contextlib.suppress(Exception):
                refreshed = await self._refresh_preflight_async()
                refreshed_preflight = refreshed.get("preflight")

            self._emit_js(
                "run_finished",
                {
                    "summary": summary.model_dump(mode="json"),
                    "completed_outputs": list(self._completed_outputs),
                    "output_usage": dict(self._output_usage),
                    "output_costs": dict(self._output_costs),
                    "sound_on_complete": self._config.sound_on_complete,
                    "preflight": refreshed_preflight,
                },
            )
            if (
                self._config.notify_on_complete
                and not summary.cancelled
                and (summary.processed > 0 or summary.failed > 0)
            ):
                has_only_errors = summary.failed > 0 and summary.processed == 0
                if self._config.ui_language == "it":
                    title = (
                        "DnD Scribe — Trascrizione terminata con errori"
                        if has_only_errors
                        else "DnD Scribe — Trascrizione completata"
                    )
                    body = (
                        f"{summary.processed} completati, {summary.skipped} saltati, "
                        f"{summary.failed} falliti."
                    )
                else:
                    title = (
                        "DnD Scribe — Transcription Finished with Errors"
                        if has_only_errors
                        else "DnD Scribe — Transcription Complete"
                    )
                    body = (
                        f"{summary.processed} processed, {summary.skipped} skipped, "
                        f"{summary.failed} failed."
                    )
                send_desktop_notification(title, body)
        except (AuthenticationError, RateLimitError) as exc:
            refreshed_preflight = None
            with contextlib.suppress(Exception):
                refreshed = await self._refresh_preflight_async()
                refreshed_preflight = refreshed.get("preflight")
            self._emit_js(
                "run_error",
                {
                    "title": "Gemini API Error",
                    "message": exc.user_message,
                    "preflight": refreshed_preflight,
                },
            )
        except DnDScribeError as exc:
            refreshed_preflight = None
            with contextlib.suppress(Exception):
                refreshed = await self._refresh_preflight_async()
                refreshed_preflight = refreshed.get("preflight")
            self._emit_js(
                "run_error",
                {
                    "title": "Processing Error",
                    "message": exc.user_message,
                    "preflight": refreshed_preflight,
                },
            )
        except Exception as exc:
            logger.exception("Unexpected pipeline failure")
            refreshed_preflight = None
            with contextlib.suppress(Exception):
                refreshed = await self._refresh_preflight_async()
                refreshed_preflight = refreshed.get("preflight")
            self._emit_js(
                "run_error",
                {
                    "title": "Unexpected Error",
                    "message": f"Unexpected error: {exc}",
                    "preflight": refreshed_preflight,
                },
            )
        finally:
            self._is_running = False
            self._cancel_event = None
            self._emit_js(
                "progress",
                {
                    "stage": PipelineStage.COMPLETED.value
                    if self._completed_outputs
                    else "idle",
                    "message": "",
                    "is_running": False,
                },
            )

    async def _run_pipeline_async(
        self,
        target_path: Path,
        members: list[PartyMember],
    ) -> None:
        glossary = self._config_manager.get_active_glossary(self._config)
        await self._execute_background_task(
            lambda pipeline, on_progress: pipeline.run(
                target_path,
                model=self._config.selected_model,
                summary_model=self._config.summary_model or None,
                chunk_prompt_template=self._config.chunk_prompt,
                summary_prompt_template=self._config.summary_prompt,
                party_members=members,
                campaign_glossary=glossary,
                output_language=self._config.output_language,
                skip_existing_in_batch=not self._config.overwrite_existing,
                chunking=self._config.chunking_config,
                phase1_thinking_mode=self._config.phase1_thinking_mode,
                phase2_thinking_mode=self._config.phase2_thinking_mode,
                trim_silence=self._config.trim_silence,
                on_progress=on_progress,
                cancel_event=self._cancel_event,
            )
        )

    async def _run_regenerate_summary_async(
        self,
        notes_path: Path,
        members: list[PartyMember],
    ) -> None:
        glossary = self._config_manager.get_active_glossary(self._config)
        target_model = self._config.summary_model or self._config.selected_model
        chunking = self._config.chunking_config

        async def _worker(
            pipeline: TranscriptionPipeline,
            on_progress: ProgressCallback,
        ) -> BatchSummary:
            result = await pipeline.regenerate_summary(
                notes_path,
                model=target_model,
                summary_prompt_template=self._config.summary_prompt,
                party_members=members,
                campaign_glossary=glossary,
                output_language=self._config.output_language,
                thinking_mode=self._config.phase2_thinking_mode,
                max_rate_limit_retries=chunking.max_rate_limit_retries,
                retry_cooldown_seconds=chunking.request_delay_seconds,
                on_progress=on_progress,
                cancel_event=self._cancel_event,
            )
            return BatchSummary(
                processed=1,
                results=[result],
                usage=result.usage,
            )

        await self._execute_background_task(_worker, cost_model_id=target_model)

    def read_notes_file(self, path_str: str) -> dict[str, Any]:
        """Read UTF-8 Markdown content, split sections, and suggest glossary terms."""
        target = Path(path_str)
        if not target.is_file():
            return {"ok": False, "error": f"Notes file not found: {target.name}"}
        try:
            content = target.read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": f"Unable to read '{target.name}': {exc}"}
        sections = split_notes_sections(content)
        suggestions = extract_glossary_suggestions(
            sections.summary_markdown,
            self._config_manager.get_active_glossary(self._config),
            self._config_manager.get_active_members(self._config),
        )
        return {
            "ok": True,
            "path": str(target),
            "file_name": target.name,
            "content": content,
            "summary_markdown": sections.summary_markdown,
            "transcript_markdown": sections.transcript_markdown,
            "glossary_suggestions": suggestions,
            "estimated_cost": (
                None if self._config.is_free_tier else self._output_costs.get(str(target))
            ),
        }

    def replace_in_notes(
        self,
        notes_path_str: str,
        find_text: str,
        replace_text: str,
        case_sensitive: bool = False,
        whole_word: bool = False,
    ) -> dict[str, Any]:
        """Apply literal atomic Find & Replace to an existing ``*_notes.md`` file."""
        if self._is_running:
            return {
                "ok": False,
                "error": "Cannot edit notes while a transcription is in progress.",
            }
        target = Path(notes_path_str)
        try:
            result = replace_in_notes_file(
                target,
                find_text,
                replace_text,
                case_sensitive=bool(case_sensitive),
                whole_word=bool(whole_word),
            )
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}

        suggestions = extract_glossary_suggestions(
            result.sections.summary_markdown,
            self._config_manager.get_active_glossary(self._config),
            self._config_manager.get_active_members(self._config),
        )
        return {
            "ok": True,
            "path": str(target),
            "replacements": result.replacements,
            "content": result.content,
            "summary_markdown": result.sections.summary_markdown,
            "transcript_markdown": result.sections.transcript_markdown,
            "glossary_suggestions": suggestions,
        }

    def add_glossary_terms(self, terms: list[str]) -> dict[str, Any]:
        """Merge selected candidate terms into the active campaign glossary."""
        current = self._config_manager.get_active_glossary(self._config)
        merged = merge_glossary_terms(current, terms)
        updated = self._update_active_preset(
            self._config.model_copy(update={"working_glossary": merged}),
            glossary=merged,
        )
        try:
            self._config_manager.save(updated)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        self._config = updated
        return {"ok": True, "glossary": merged}

    def open_external_url(self, url: str) -> dict[str, Any]:
        """Open an ``http`` or ``https`` link in the user's default browser."""
        try:
            open_external_url(url)
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        return {"ok": True}

    def open_file(self, path_str: str) -> dict[str, Any]:
        """Open a generated file using the operating system's default viewer."""
        try:
            open_path_in_default_app(Path(path_str))
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        return {"ok": True}

    def open_folder(self, path_str: str) -> dict[str, Any]:
        """Open the containing folder and highlight the generated file."""
        try:
            reveal_in_file_manager(Path(path_str))
        except DnDScribeError as exc:
            return {"ok": False, "error": exc.user_message}
        return {"ok": True}
