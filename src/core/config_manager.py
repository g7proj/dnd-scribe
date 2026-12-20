"""Application configuration, party roster schemas, and secure local persistence."""

from __future__ import annotations

import locale
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

import platformdirs
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from src.core.exceptions import ConfigurationError
from src.core.prompts import DEFAULT_CHUNK_PROMPT, DEFAULT_SUMMARY_PROMPT

APP_NAME = "dnd-scribe"
CONFIG_FILENAME = "config.json"

SUPPORTED_OUTPUT_LANGUAGES: tuple[tuple[str, str], ...] = (
    ("auto", "Auto (Match Audio Language)"),
    ("English", "English"),
    ("Italian", "Italian"),
    ("Spanish", "Spanish"),
    ("French", "French"),
    ("German", "German"),
    ("Portuguese", "Portuguese"),
)

SUPPORTED_UI_LANGUAGES: tuple[str, ...] = ("en", "it")

QUALITY_PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "phase1_thinking_mode": "low",
        "phase2_thinking_mode": "default",
        "enable_chunking": True,
        "chunk_duration_minutes": 60,
        "chunk_overlap_seconds": 60,
        "trim_silence": False,
    },
    "free_tier": {
        "is_free_tier": True,
        "phase1_thinking_mode": "off",
        "phase2_thinking_mode": "low",
        "enable_chunking": True,
        "chunk_duration_minutes": 60,
        "chunk_overlap_seconds": 60,
        "request_delay_seconds": 65,
        "trim_silence": True,
    },
    "max_quality": {
        "phase1_thinking_mode": "default",
        "phase2_thinking_mode": "high",
        "enable_chunking": True,
        "chunk_duration_minutes": 60,
        "chunk_overlap_seconds": 60,
        "trim_silence": False,
    },
}

PHASE1_THINKING_MODES: tuple[str, ...] = ("off", "low", "default")
PHASE2_THINKING_MODES: tuple[str, ...] = ("off", "low", "default", "high")


def detect_default_ui_language() -> str:
    """Detect the preferred default UI language from the operating system locale.

    Inspects ``locale.getlocale()`` and falls back to ``LC_ALL`` / ``LANG``
    environment variables. Returns ``"it"`` for Italian locales and ``"en"``
    for everything else.

    Returns:
        Normalized UI language code (``"en"`` or ``"it"``).
    """
    raw_locale = ""
    try:
        loc_info = locale.getlocale()
        if loc_info and loc_info[0]:
            raw_locale = loc_info[0]
    except (ValueError, AttributeError):
        raw_locale = ""

    if not raw_locale:
        raw_locale = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""

    return "it" if raw_locale.strip().lower().startswith("it") else "en"


def mask_api_key(api_key: str) -> str:
    """Return a masked representation of an API key safe for logs and summaries.

    Args:
        api_key: Raw API key string.

    Returns:
        Empty string when blank, ``"****"`` for short keys, or ``"<first4>...<last4>"``.
    """
    stripped = api_key.strip()
    if not stripped:
        return ""
    if len(stripped) <= 8:
        return "****"
    return f"{stripped[:4]}...{stripped[-4:]}"


def redact_secret(text: str, secret: str) -> str:
    """Replace occurrences of a secret string with ``[REDACTED]``.

    Args:
        text: Input log or error text.
        secret: Secret value to scrub if non-empty.

    Returns:
        Sanitized text with all literal occurrences of ``secret`` removed.
    """
    cleaned = secret.strip()
    if not cleaned:
        return text
    return text.replace(cleaned, "[REDACTED]")


class SecretRedactingFilter(logging.Filter):
    """Logging filter that scrubs registered secrets from emitted log records."""

    def __init__(self, initial_secret: str = "") -> None:
        """Initialize the redacting filter.

        Args:
            initial_secret: Optional initial secret to redact.
        """
        super().__init__()
        self._secrets: set[str] = set()
        if initial_secret.strip():
            self._secrets.add(initial_secret.strip())

    def set_secret(self, secret: str) -> None:
        """Register an active secret so future log records never leak it.

        Args:
            secret: Secret value to add to the redaction set.
        """
        cleaned = secret.strip()
        if cleaned:
            self._secrets.add(cleaned)

    def clear_secrets(self) -> None:
        """Remove all registered secrets from the filter."""
        self._secrets.clear()

    def filter(self, record: logging.LogRecord) -> bool:
        """Scrub registered secrets from ``record.msg`` and ``record.args``.

        Args:
            record: Log record about to be emitted.

        Returns:
            Always ``True`` so the sanitized record continues to handlers.
        """
        if not self._secrets:
            return True

        if isinstance(record.msg, str):
            msg = record.msg
            for secret in self._secrets:
                msg = redact_secret(msg, secret)
            record.msg = msg

        if isinstance(record.args, tuple):
            record.args = tuple(self._redact_arg(arg) for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: self._redact_arg(val) for key, val in record.args.items()}

        return True

    def _redact_arg(self, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        result = value
        for secret in self._secrets:
            result = redact_secret(result, secret)
        return result


class PartyMember(BaseModel):
    """Represents a single participant at the tabletop RPG session."""

    model_config = ConfigDict(extra="ignore")

    player_name: str
    character_name: str = ""
    is_dm: bool = False

    @field_validator("player_name")
    @classmethod
    def _validate_player_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Player name cannot be empty.")
        return stripped

    @field_validator("character_name")
    @classmethod
    def _strip_optional_text(cls, value: str) -> str:
        return value.strip()


class CampaignPreset(BaseModel):
    """Named party roster preset for quick campaign switching."""

    name: str
    members: list[PartyMember] = Field(default_factory=list)
    glossary: str = ""

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Campaign preset name cannot be empty.")
        return stripped

    @field_validator("glossary")
    @classmethod
    def _strip_glossary(cls, value: str) -> str:
        return value.strip()


class ChunkingConfig(BaseModel):
    """Settings governing long-audio splitting and rate-limit pacing."""

    enabled: bool = True
    is_free_tier: bool = True
    chunk_duration_minutes: int = Field(default=60, ge=10, le=180)
    overlap_seconds: int = Field(default=60, ge=0, le=300)
    request_delay_seconds: int = Field(default=65, ge=0, le=300)
    max_rate_limit_retries: int = Field(default=2, ge=0, le=5)
    silence_search_window_seconds: int = Field(default=90, ge=0, le=300)

    @property
    def effective_request_delay_seconds(self) -> int:
        """Return active cooldown seconds (0 on Paid Tier, configured delay on Free Tier)."""
        return self.request_delay_seconds if self.is_free_tier else 0


class AppConfig(BaseModel):
    """Top-level persisted application configuration."""

    api_key: str = ""
    selected_model: str = ""
    summary_model: str = ""
    show_preview_models: bool = False
    output_language: str = "auto"
    ui_language: str = "en"
    theme: str = "dark"
    notify_on_complete: bool = True
    sound_on_complete: bool = True
    overwrite_existing: bool = False
    chunk_prompt: str = DEFAULT_CHUNK_PROMPT
    summary_prompt: str = DEFAULT_SUMMARY_PROMPT
    active_preset: str | None = None
    presets: list[CampaignPreset] = Field(default_factory=list)
    working_roster: list[PartyMember] = Field(default_factory=list)
    working_glossary: str = ""
    last_input_dir: str | None = None
    enable_chunking: bool = True
    is_free_tier: bool = True
    chunk_duration_minutes: int = Field(default=60, ge=10, le=180)
    chunk_overlap_seconds: int = Field(default=60, ge=0, le=300)
    request_delay_seconds: int = Field(default=65, ge=0, le=300)
    phase1_thinking_mode: str = "low"
    phase2_thinking_mode: str = "default"
    trim_silence: bool = False

    @property
    def chunking_config(self) -> ChunkingConfig:
        """Build a ``ChunkingConfig`` reflecting persisted chunking and tier settings."""
        return ChunkingConfig(
            enabled=self.enable_chunking,
            is_free_tier=self.is_free_tier,
            chunk_duration_minutes=self.chunk_duration_minutes,
            overlap_seconds=self.chunk_overlap_seconds,
            request_delay_seconds=self.request_delay_seconds,
        )

    @field_validator(
        "api_key",
        "selected_model",
        "summary_model",
        "output_language",
        "working_glossary",
    )
    @classmethod
    def _strip_key_and_model(cls, value: str) -> str:
        return value.strip()

    @field_validator("ui_language")
    @classmethod
    def _normalize_ui_language(cls, value: str) -> str:
        return "it" if value.strip().lower() == "it" else "en"

    @field_validator("theme")
    @classmethod
    def _normalize_theme(cls, value: str) -> str:
        return "light" if value.strip().lower() == "light" else "dark"

    @field_validator("chunk_prompt")
    @classmethod
    def _validate_chunk_prompt(cls, value: str) -> str:
        return value if value.strip() else DEFAULT_CHUNK_PROMPT

    @field_validator("summary_prompt")
    @classmethod
    def _validate_summary_prompt(cls, value: str) -> str:
        return value if value.strip() else DEFAULT_SUMMARY_PROMPT

    @field_validator("phase1_thinking_mode")
    @classmethod
    def _normalize_phase1_thinking(cls, value: str) -> str:
        cleaned = value.strip().lower()
        return cleaned if cleaned in PHASE1_THINKING_MODES else "low"

    @field_validator("phase2_thinking_mode")
    @classmethod
    def _normalize_phase2_thinking(cls, value: str) -> str:
        cleaned = value.strip().lower()
        return cleaned if cleaned in PHASE2_THINKING_MODES else "default"

    def __repr__(self) -> str:
        """Return a safe string representation with the API key masked."""
        return (
            f"AppConfig(api_key={mask_api_key(self.api_key)!r}, "
            f"selected_model={self.selected_model!r}, "
            f"active_preset={self.active_preset!r}, "
            f"presets={len(self.presets)})"
        )

    def __str__(self) -> str:
        """Return a safe human-readable string with the API key masked."""
        return self.__repr__()


class ConfigManager:
    """Manages loading, saving, and mutating DnD Scribe configuration on disk."""

    def __init__(self, config_dir: Path | None = None) -> None:
        """Initialize the configuration manager.

        Args:
            config_dir: Optional override directory (useful for tests). Defaults to
                ``platformdirs.user_config_dir("dnd-scribe", appauthor=False)``.
        """
        self.config_dir = config_dir or Path(
            platformdirs.user_config_dir(APP_NAME, appauthor=False)
        )

    @property
    def config_path(self) -> Path:
        """Return the path to the persisted JSON configuration file."""
        return self.config_dir / CONFIG_FILENAME

    def load(self) -> AppConfig:
        """Load configuration from disk or initialize defaults.

        Falls back to the ``GEMINI_API_KEY`` environment variable in memory when no
        saved API key is present.

        Returns:
            Validated ``AppConfig`` instance.

        Raises:
            ConfigurationError: If the configuration file is malformed or invalid.
        """
        env_key = os.environ.get("GEMINI_API_KEY", "").strip()
        if not self.config_path.exists():
            return AppConfig(api_key=env_key, ui_language=detect_default_ui_language())

        try:
            raw_text = self.config_path.read_text(encoding="utf-8")
            config = AppConfig.model_validate_json(raw_text)
        except (OSError, ValidationError, ValueError) as exc:
            raise ConfigurationError(
                f"Failed to load configuration from '{self.config_path}': {exc}",
                user_message=(
                    "Your saved configuration file is unreadable or corrupted. "
                    "Fix or remove the file and restart DnD Scribe."
                ),
            ) from exc

        if not config.api_key and env_key:
            config = config.model_copy(update={"api_key": env_key})
        return config

    def save(self, config: AppConfig) -> None:
        """Atomically persist configuration to disk with restrictive POSIX permissions.

        Args:
            config: Validated configuration object to serialize.

        Raises:
            ConfigurationError: If writing the file fails.
        """
        payload = config.model_dump_json(indent=2) + "\n"
        tmp_path: Path | None = None
        try:
            self.config_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.config_dir,
                prefix=".config_",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(payload)

            if os.name != "nt":
                os.chmod(tmp_path, 0o600)

            os.replace(tmp_path, self.config_path)
            tmp_path = None
        except OSError as exc:
            raise ConfigurationError(
                f"Failed to save configuration to '{self.config_path}': {exc}",
                user_message="Could not save settings to disk. Check folder permissions.",
            ) from exc
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    @staticmethod
    def upsert_preset(config: AppConfig, preset: CampaignPreset) -> AppConfig:
        """Insert or update a campaign preset and set it as active.

        Args:
            config: Existing configuration object.
            preset: Campaign preset to add or replace (matched case-insensitively).

        Returns:
            Updated ``AppConfig`` copy.
        """
        updated_presets: list[CampaignPreset] = []
        replaced = False
        target_key = preset.name.casefold()
        for existing in config.presets:
            if existing.name.casefold() == target_key:
                updated_presets.append(preset)
                replaced = True
            else:
                updated_presets.append(existing)

        if not replaced:
            updated_presets.append(preset)

        return config.model_copy(
            update={"presets": updated_presets, "active_preset": preset.name}
        )

    @staticmethod
    def delete_preset(config: AppConfig, preset_name: str) -> AppConfig:
        """Delete a named campaign preset and update ``active_preset`` if needed.

        Args:
            config: Existing configuration object.
            preset_name: Name of the preset to delete.

        Returns:
            Updated ``AppConfig`` copy.
        """
        target_key = preset_name.strip().casefold()
        remaining = [
            preset for preset in config.presets if preset.name.casefold() != target_key
        ]
        next_active = config.active_preset
        if next_active and next_active.casefold() == target_key:
            next_active = remaining[0].name if remaining else None

        return config.model_copy(update={"presets": remaining, "active_preset": next_active})

    @staticmethod
    def get_active_members(config: AppConfig) -> list[PartyMember]:
        """Return the active party members from the selected preset or working roster.

        Args:
            config: Application configuration.

        Returns:
            Copy of the active preset's member list, or ``config.working_roster``.
        """
        if config.active_preset:
            target_key = config.active_preset.casefold()
            for preset in config.presets:
                if preset.name.casefold() == target_key:
                    return list(preset.members)
        return list(config.working_roster)

    @staticmethod
    def get_active_glossary(config: AppConfig) -> str:
        """Return the canonical glossary from the active preset or working glossary."""
        if config.active_preset:
            target_key = config.active_preset.casefold()
            for preset in config.presets:
                if preset.name.casefold() == target_key:
                    return preset.glossary
        return config.working_glossary
