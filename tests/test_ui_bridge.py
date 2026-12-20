"""Unit tests for the pywebview DesktopBridge API layer."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.audio_converter import AudioConverter
from src.core.config_manager import ConfigManager
from src.core.gemini_client import GeminiClient, ModelInfo
from src.core.pipeline import BatchSummary, TranscriptionPipeline
from src.ui.bridge import DesktopBridge


def test_bridge_mode_switch_clears_selected_path_and_persists_roster(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Switching input mode must clear stale selected_input_path; roster edits persist."""
    audio_file = tmp_path / "session.mp3"
    audio_file.write_bytes(b"MP3")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=1200.0)

    mock_client = MagicMock(spec=GeminiClient)
    mock_client.list_generate_content_models = AsyncMock(
        return_value=[
            ModelInfo(
                id="gemini-4-hydrogen",
                name="models/gemini-4-hydrogen",
                display_name="Gemini 4 Hydrogen",
                input_token_limit=1_048_576,
                output_token_limit=65_536,
            ),
            ModelInfo(
                id="gemini-4-hydrogen-preview",
                name="models/gemini-4-hydrogen-preview",
                display_name="Gemini 4 Hydrogen Preview",
                input_token_limit=1_048_576,
                output_token_limit=65_536,
            ),
        ]
    )
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
    )
    try:
        init_state = bridge.get_initial_state()
        assert init_state["input_mode"] == "file"
        assert init_state["theme"] == "dark"

        theme_res = bridge.set_theme("light")
        assert theme_res == {"ok": True, "theme": "light"}
        assert bridge.get_initial_state()["theme"] == "light"

        # Immediate API plan persistence
        plan_res = bridge.set_api_plan(False)
        assert plan_res["ok"] is True
        assert plan_res["is_free_tier"] is False
        assert bridge.get_initial_state()["chunking"]["is_free_tier"] is False

        # Save settings with Paid Tier + split prompts
        save_res = bridge.save_settings(
            {
                "api_key": "test-key-123",
                "selected_model": "gemini-4-hydrogen",
                "summary_model": "gemini-4-neon",
                "show_preview_models": False,
                "output_language": "English",
                "phase1_thinking_mode": "low",
                "phase2_thinking_mode": "high",
                "trim_silence": True,
                "chunk_prompt": "Custom chunk prompt {party_info}",
                "summary_prompt": "Custom summary prompt {party_info}",
                "chunking": {
                    "enabled": True,
                    "is_free_tier": False,
                    "chunk_duration_minutes": 60,
                    "overlap_seconds": 60,
                    "request_delay_seconds": 65,
                },
            }
        )
        assert save_res["ok"] is True
        assert save_res["state"]["summary_model"] == "gemini-4-neon"
        assert save_res["state"]["trim_silence"] is True
        assert save_res["state"]["phase1_thinking_mode"] == "low"
        assert save_res["state"]["phase2_thinking_mode"] == "high"
        assert save_res["state"]["chunking"]["is_free_tier"] is False
        assert save_res["state"]["chunk_prompt"] == "Custom chunk prompt {party_info}"
        assert save_res["state"]["summary_prompt"] == "Custom summary prompt {party_info}"

        # Simulate a selected file via mock window dialog
        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [str(audio_file)]
        bridge.set_window(mock_window)

        browse_res = bridge.browse_input("file")
        assert browse_res["selected_input_path"] == str(audio_file)
        assert browse_res["existing_notes_path"] is None
        assert browse_res["preflight"]["pending_files"] == 1

        # Changing API plan with a file selected must return an unwrapped preflight report
        plan_free = bridge.set_api_plan(True)
        assert plan_free["ok"] is True
        assert plan_free["preflight"]["pending_files"] == 1
        assert "files" in plan_free["preflight"]
        plan_paid = bridge.set_api_plan(False)
        assert plan_paid["ok"] is True
        assert plan_paid["preflight"]["pending_files"] == 1
        assert "files" in plan_paid["preflight"]

        existing_notes = tmp_path / "session_notes.md"
        existing_notes.write_text(
            "## 1. Structured Session Summary\nOld\n\n"
            "## 2. Cleaned Diarized Transcript\n**[Denis / Resner]:** Hi!",
            encoding="utf-8",
        )
        browse_existing = bridge.browse_input("file")
        assert browse_existing["existing_notes_path"] == str(existing_notes)
        assert bridge.regenerate_summary(str(tmp_path / "missing_notes.md"))["ok"] is False

        # Switching to folder mode must clear stale file selection
        mode_res = bridge.set_input_mode("folder")
        assert mode_res["selected_input_path"] == ""
        assert mode_res["preflight"] is None
        start_res = bridge.start_transcription()
        assert start_res["ok"] is False

        # Working roster persistence
        roster_res = bridge.set_working_roster(
            [
                {"player_name": "Gianluca", "character_name": "", "is_dm": True},
                {"player_name": "Denis", "character_name": "Resner", "is_dm": False},
            ]
        )
        assert len(roster_res["members"]) == 2

        glossary_res = bridge.set_working_glossary("Osgel, Tirin, Waterdeep")
        assert glossary_res == {"ok": True, "glossary": "Osgel, Tirin, Waterdeep"}
        assert bridge.get_initial_state()["glossary"] == "Osgel, Tirin, Waterdeep"

        preset_res = bridge.save_preset(
            "Storm King",
            [{"player_name": "Gianluca", "character_name": "", "is_dm": True}],
            "Bryn Shander, Auril",
        )
        assert preset_res["ok"] is True
        assert preset_res["glossary"] == "Bryn Shander, Auril"

        # Model refresh & preview toggle
        models_res = bridge.refresh_models("test-key-123", False)
        assert [m["id"] for m in models_res["models"]] == ["gemini-4-hydrogen"]
        assert models_res["hidden_preview_count"] == 1

        preview_res = bridge.set_show_preview_models(True)
        assert len(preview_res["models"]) == 2

        # Read generated notes + OS utils delegation
        notes_file = tmp_path / "session_notes.md"
        notes_file.write_text("# Notes\n\nContent", encoding="utf-8")
        read_res = bridge.read_notes_file(str(notes_file))
        assert read_res["ok"] is True
        assert "Content" in read_res["content"]

        opened: list[Path] = []
        revealed: list[Path] = []
        monkeypatch.setattr("src.ui.bridge.open_path_in_default_app", opened.append)
        monkeypatch.setattr("src.ui.bridge.reveal_in_file_manager", revealed.append)
        assert bridge.open_file(str(notes_file))["ok"] is True
        assert bridge.open_folder(str(notes_file))["ok"] is True
        assert opened == [notes_file]
        assert revealed == [notes_file]
    finally:
        bridge.shutdown()


def test_bridge_ui_language_notifications_and_quality_presets(
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bridge should persist UI language, notifications, and apply presets cleanly."""
    mock_client = MagicMock(spec=GeminiClient)
    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=MagicMock(spec=AudioConverter),
        gemini_client_factory=lambda _: mock_client,
    )
    try:
        bridge.get_initial_state()

        lang_res = bridge.set_ui_language("it")
        assert lang_res == {"ok": True, "ui_language": "it"}
        assert bridge.get_initial_state()["ui_language"] == "it"

        assert bridge.set_ui_language("de")["ui_language"] == "en"

        notif_res = bridge.set_notifications(False, True)
        assert notif_res == {
            "ok": True,
            "notify_on_complete": False,
            "sound_on_complete": True,
        }
        reloaded = bridge.get_initial_state()
        assert reloaded["notify_on_complete"] is False
        assert reloaded["sound_on_complete"] is True

        # Switch to Paid Tier first, then verify balanced/max_quality keep Paid Tier
        bridge.set_api_plan(False)
        balanced_res = bridge.apply_quality_preset("balanced")
        assert balanced_res["ok"] is True
        assert balanced_res["state"]["chunking"]["is_free_tier"] is False
        assert balanced_res["state"]["phase1_thinking_mode"] == "low"
        assert balanced_res["state"]["phase2_thinking_mode"] == "default"
        assert balanced_res["state"]["trim_silence"] is False

        max_res = bridge.apply_quality_preset("max_quality")
        assert max_res["ok"] is True
        assert max_res["state"]["chunking"]["is_free_tier"] is False
        assert max_res["state"]["phase1_thinking_mode"] == "default"
        assert max_res["state"]["phase2_thinking_mode"] == "high"

        free_res = bridge.apply_quality_preset("free_tier")
        assert free_res["ok"] is True
        assert free_res["state"]["chunking"]["is_free_tier"] is True
        assert free_res["state"]["phase1_thinking_mode"] == "off"
        assert free_res["state"]["phase2_thinking_mode"] == "low"
        assert free_res["state"]["trim_silence"] is True

        bad_res = bridge.apply_quality_preset("nonexistent")
        assert bad_res["ok"] is False

        # Verify completion notification and sound payload behavior
        notifications: list[tuple[str, str]] = []
        emitted: list[tuple[str, dict[str, object]]] = []
        monkeypatch.setattr(
            "src.ui.bridge.send_desktop_notification",
            lambda title, body: notifications.append((title, body)) or True,
        )
        monkeypatch.setattr(
            bridge,
            "_emit_js",
            lambda name, payload: emitted.append((name, payload)),
        )
        bridge.save_settings({"api_key": "test-key-123", "selected_model": "gemini-4-hydrogen"})

        async def _fake_worker(
            _pipeline: TranscriptionPipeline,
            _on_progress: object,
        ) -> BatchSummary:
            return BatchSummary(processed=1, skipped=0, failed=0, cancelled=False)

        async def _cancelled_worker(
            _pipeline: TranscriptionPipeline,
            _on_progress: object,
        ) -> BatchSummary:
            return BatchSummary(processed=0, skipped=0, failed=0, cancelled=True)

        # notify_on_complete is False -> no notification
        bridge._run_coro(bridge._execute_background_task(_fake_worker))
        assert notifications == []
        run_finished = [payload for name, payload in emitted if name == "run_finished"]
        assert run_finished[-1]["sound_on_complete"] is True

        # Enable notifications in Italian
        bridge.set_ui_language("it")
        bridge.set_notifications(True, False)
        bridge._run_coro(bridge._execute_background_task(_fake_worker))
        assert len(notifications) == 1
        assert "Trascrizione completata" in notifications[0][0]
        run_finished = [payload for name, payload in emitted if name == "run_finished"]
        assert run_finished[-1]["sound_on_complete"] is False

        # Cancelled runs should not trigger desktop notification
        bridge._run_coro(bridge._execute_background_task(_cancelled_worker))
        assert len(notifications) == 1

        # English notification
        bridge.set_ui_language("en")
        bridge._run_coro(bridge._execute_background_task(_fake_worker))
        assert len(notifications) == 2
        assert "Transcription Complete" in notifications[1][0]
    finally:
        bridge.shutdown()


def test_bridge_notes_tools_and_glossary_enrichment(
    tmp_path: Path,
    tmp_config_dir: Path,
) -> None:
    """Bridge should split notes, guard/apply atomic Find & Replace, and merge glossary."""
    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=MagicMock(spec=AudioConverter),
        gemini_client_factory=lambda _: MagicMock(spec=GeminiClient),
    )
    try:
        bridge.get_initial_state()
        bridge.save_preset(
            "Ravenloft",
            [{"player_name": "Denis", "character_name": "Resner", "is_dm": False}],
            "Osgel",
        )
        notes_file = tmp_path / "session_notes.md"
        notes_file.write_text(
            "## 1. Structured Session Summary\n\n"
            "### NPCs Encountered\n"
            "- **Maddam Eva:** Fortune teller.\n"
            "- **Osgel:** Known ally.\n"
            "- **Resner:** Party member.\n\n"
            "## 2. Cleaned Diarized Transcript\n\n"
            "**[DM]:** Maddam Eva speaks.",
            encoding="utf-8",
        )

        read_res = bridge.read_notes_file(str(notes_file))
        assert read_res["ok"] is True
        assert "### NPCs Encountered" in read_res["summary_markdown"]
        assert read_res["transcript_markdown"] == "**[DM]:** Maddam Eva speaks."
        assert read_res["glossary_suggestions"] == ["Maddam Eva"]

        # Running guard rejects edits during active transcription
        bridge._is_running = True
        blocked = bridge.replace_in_notes(str(notes_file), "Maddam", "Madam")
        assert blocked["ok"] is False
        bridge._is_running = False

        # Atomic Find & Replace refreshes content, sections, and suggestions
        replaced = bridge.replace_in_notes(str(notes_file), "Maddam", "Madam")
        assert replaced["ok"] is True
        assert replaced["replacements"] == 2
        assert replaced["glossary_suggestions"] == ["Madam Eva"]
        assert "Madam Eva" in replaced["transcript_markdown"]

        # Add glossary term merges into working glossary AND active preset
        added = bridge.add_glossary_terms(["Madam Eva", "osgel", "Barovia"])
        assert added == {"ok": True, "glossary": "Osgel, Madam Eva, Barovia"}
        assert bridge.get_initial_state()["glossary"] == "Osgel, Madam Eva, Barovia"

        # Now suggestions should exclude the newly added term
        refreshed = bridge.read_notes_file(str(notes_file))
        assert refreshed["glossary_suggestions"] == []
    finally:
        bridge.shutdown()
