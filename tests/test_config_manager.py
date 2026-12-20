"""Unit tests for configuration management, presets, and secret redaction."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from src.core.config_manager import (
    QUALITY_PRESETS,
    AppConfig,
    CampaignPreset,
    ConfigManager,
    PartyMember,
    SecretRedactingFilter,
    detect_default_ui_language,
    mask_api_key,
    redact_secret,
)
from src.core.exceptions import ConfigurationError
from src.core.prompts import DEFAULT_CHUNK_PROMPT, DEFAULT_SUMMARY_PROMPT


def test_mask_and_redact_helpers() -> None:
    """API key masking and secret redaction should obscure sensitive values."""
    assert mask_api_key("") == ""
    assert mask_api_key("short") == "****"
    assert mask_api_key("AIzaSy1234567890ABCD") == "AIza...ABCD"

    secret = "AIzaSySecretKey12345"
    assert redact_secret(f"Error with {secret} in request", secret) == (
        "Error with [REDACTED] in request"
    )
    assert redact_secret("No secret here", "") == "No secret here"


def test_secret_redacting_filter_scrubs_logs() -> None:
    """SecretRedactingFilter must redact registered secrets from log messages and args."""
    secret = "AIzaSyVerySecretToken99"
    log_filter = SecretRedactingFilter(secret)
    record = logging.LogRecord(
        name="dnd_scribe.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Using key AIzaSyVerySecretToken99 with arg %s",
        args=("AIzaSyVerySecretToken99",),
        exc_info=None,
    )

    assert log_filter.filter(record) is True
    assert secret not in str(record.msg)
    assert secret not in str(record.args)
    assert "[REDACTED]" in str(record.msg)


def test_app_config_repr_masks_api_key() -> None:
    """AppConfig repr and str must never expose the raw API key."""
    secret = "AIzaSySensitiveValueXYZ"
    cfg = AppConfig(api_key=secret, selected_model="gemini-2.5-pro")
    assert secret not in repr(cfg)
    assert secret not in str(cfg)
    assert "AIza...eXYZ" in repr(cfg)


def test_load_defaults_and_env_fallback(
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing config should load defaults and fall back to GEMINI_API_KEY env var."""
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret-123456")
    manager = ConfigManager(config_dir=tmp_config_dir)
    config = manager.load()

    assert config.api_key == "env-secret-123456"
    assert config.show_preview_models is False
    assert config.output_language == "auto"
    assert config.ui_language in ("en", "it")
    assert config.theme == "dark"
    assert config.notify_on_complete is True
    assert config.sound_on_complete is True
    assert config.overwrite_existing is False
    assert config.enable_chunking is True
    assert config.is_free_tier is True
    assert config.chunk_duration_minutes == 60
    assert config.chunk_overlap_seconds == 60
    assert config.request_delay_seconds == 65
    assert config.chunk_prompt == DEFAULT_CHUNK_PROMPT
    assert config.summary_prompt == DEFAULT_SUMMARY_PROMPT
    assert config.phase1_thinking_mode == "low"
    assert config.phase2_thinking_mode == "default"
    assert config.trim_silence is True
    assert config.presets == []


def test_save_and_load_roundtrip(
    tmp_config_dir: Path,
    sample_members: list[PartyMember],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Saving and reloading AppConfig should preserve all fields and presets."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    manager = ConfigManager(config_dir=tmp_config_dir)
    preset = CampaignPreset(name="Curse of Strahd", members=sample_members)
    cfg = AppConfig(
        api_key="AIzaSySavedKey12345",
        selected_model="gemini-4-hydrogen",
        summary_model="gemini-4-neon",
        show_preview_models=True,
        output_language="Italian",
        ui_language="it",
        theme="light",
        notify_on_complete=False,
        sound_on_complete=False,
        overwrite_existing=True,
        enable_chunking=True,
        is_free_tier=False,
        chunk_duration_minutes=45,
        chunk_overlap_seconds=60,
        request_delay_seconds=70,
        phase1_thinking_mode="off",
        phase2_thinking_mode="high",
        trim_silence=True,
        active_preset="Curse of Strahd",
        presets=[preset],
        working_roster=sample_members,
        last_input_dir="C:/sessions",
    )

    manager.save(cfg)
    loaded = manager.load()

    assert loaded.api_key == "AIzaSySavedKey12345"
    assert loaded.selected_model == "gemini-4-hydrogen"
    assert loaded.summary_model == "gemini-4-neon"
    assert loaded.show_preview_models is True
    assert loaded.output_language == "Italian"
    assert loaded.ui_language == "it"
    assert loaded.theme == "light"
    assert loaded.notify_on_complete is False
    assert loaded.sound_on_complete is False
    assert AppConfig(ui_language="fr").ui_language == "en"
    assert loaded.overwrite_existing is True
    assert loaded.phase1_thinking_mode == "off"
    assert loaded.phase2_thinking_mode == "high"
    assert loaded.trim_silence is True
    assert AppConfig(theme="invalid-value").theme == "dark"
    assert AppConfig(phase1_thinking_mode="bogus").phase1_thinking_mode == "low"
    assert AppConfig(phase2_thinking_mode="bogus").phase2_thinking_mode == "default"
    assert loaded.chunking_config.enabled is True
    assert loaded.chunking_config.is_free_tier is False
    assert loaded.chunking_config.effective_request_delay_seconds == 0
    assert loaded.chunking_config.chunk_duration_minutes == 45
    assert loaded.chunking_config.overlap_seconds == 60
    assert loaded.chunking_config.request_delay_seconds == 70
    assert loaded.active_preset == "Curse of Strahd"
    assert len(loaded.presets) == 1
    assert loaded.presets[0].members[1].character_name == "Resner"


def test_load_legacy_config_ignores_role_or_class(tmp_config_dir: Path) -> None:
    """Legacy saved configs containing role_or_class should load cleanly."""
    manager = ConfigManager(config_dir=tmp_config_dir)
    manager.config_path.write_text(
        '{"presets":[{"name":"Legacy","members":[{"player_name":"Denis",'
        '"character_name":"Resner","role_or_class":"Paladin","is_dm":false}]}],'
        '"active_preset":"Legacy"}',
        encoding="utf-8",
    )
    loaded = manager.load()
    members = manager.get_active_members(loaded)
    assert len(members) == 1
    assert members[0].player_name == "Denis"
    assert members[0].character_name == "Resner"


def test_load_corrupt_json_raises_configuration_error(tmp_config_dir: Path) -> None:
    """Corrupted JSON on disk should raise ConfigurationError."""
    manager = ConfigManager(config_dir=tmp_config_dir)
    manager.config_path.write_text("{not-valid-json", encoding="utf-8")

    with pytest.raises(ConfigurationError):
        manager.load()


def test_preset_upsert_delete_and_active_members(
    sample_members: list[PartyMember],
) -> None:
    """Preset helpers should upsert case-insensitively and update active_preset cleanly."""
    cfg = AppConfig()
    preset1 = CampaignPreset(
        name="Waterdeep",
        members=sample_members[:2],
        glossary="Osgel, Tirin, Waterdeep",
    )
    cfg = ConfigManager.upsert_preset(cfg, preset1)
    assert cfg.active_preset == "Waterdeep"
    assert len(ConfigManager.get_active_members(cfg)) == 2
    assert ConfigManager.get_active_glossary(cfg) == "Osgel, Tirin, Waterdeep"

    updated = CampaignPreset(
        name="waterdeep",
        members=sample_members,
        glossary="Osgel, Tirin, Lathander",
    )
    cfg = ConfigManager.upsert_preset(cfg, updated)
    assert len(cfg.presets) == 1
    assert len(ConfigManager.get_active_members(cfg)) == 3
    assert ConfigManager.get_active_glossary(cfg) == "Osgel, Tirin, Lathander"

    cfg = ConfigManager.delete_preset(cfg, "WATERDEEP")
    assert cfg.presets == []
    assert cfg.active_preset is None
    assert ConfigManager.get_active_glossary(cfg) == ""
    assert ConfigManager.get_active_members(cfg) == []


def test_detect_default_ui_language_and_first_run_only(
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """OS locale detection should select 'it' only for Italian and only on first run."""
    monkeypatch.setattr("src.core.config_manager.locale.getlocale", lambda: ("it_IT", "UTF-8"))
    assert detect_default_ui_language() == "it"

    monkeypatch.setattr(
        "src.core.config_manager.locale.getlocale",
        lambda: ("Italian_Italy", "1252"),
    )
    assert detect_default_ui_language() == "it"

    monkeypatch.setattr("src.core.config_manager.locale.getlocale", lambda: ("en_US", "UTF-8"))
    assert detect_default_ui_language() == "en"

    monkeypatch.setattr("src.core.config_manager.locale.getlocale", lambda: (None, None))
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.setenv("LANG", "it_IT.UTF-8")
    assert detect_default_ui_language() == "it"

    manager = ConfigManager(config_dir=tmp_config_dir)
    assert manager.load().ui_language == "it"

    manager.save(AppConfig(ui_language="en"))
    assert manager.load().ui_language == "en"


def test_quality_presets_structure() -> None:
    """Quality presets should expose balanced, free_tier, and max_quality safely."""
    assert set(QUALITY_PRESETS.keys()) == {"balanced", "free_tier", "max_quality"}
    assert "is_free_tier" not in QUALITY_PRESETS["balanced"]
    assert "is_free_tier" not in QUALITY_PRESETS["max_quality"]
    assert QUALITY_PRESETS["balanced"]["trim_silence"] is True
    assert QUALITY_PRESETS["free_tier"]["is_free_tier"] is True
    assert QUALITY_PRESETS["free_tier"]["trim_silence"] is True
