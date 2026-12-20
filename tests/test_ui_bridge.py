"""Unit tests for the pywebview DesktopBridge API layer."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from webview.dom import DOMEventHandler

from src.core.audio_converter import AudioConverter
from src.core.config_manager import ChunkingConfig, ConfigManager
from src.core.gemini_client import GeminiClient, ModelInfo, TokenUsage
from src.core.pipeline import (
    BatchSummary,
    ChunkCheckpointEntry,
    FileResult,
    SessionCheckpoint,
    TranscriptionPipeline,
    _compute_session_fingerprint,
)
from src.ui.app import attach_drag_and_drop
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
        assert balanced_res["state"]["trim_silence"] is True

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


def test_bridge_discard_checkpoint_and_paid_tier_output_costs(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bridge should manage checkpoints and expose output costs only on Paid Tier."""
    ckpt_dir = tmp_path / "ckpts"
    ckpt_dir.mkdir()
    audio_file = tmp_path / "epic_session.mp3"
    audio_file.write_bytes(b"MP3")
    notes_file = tmp_path / "epic_session_notes.md"
    notes_file.write_text("# Session\n\nDone.", encoding="utf-8")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=10800.0)
    mock_client = MagicMock(spec=GeminiClient)
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
        checkpoint_dir=ckpt_dir,
    )
    try:
        bridge.get_initial_state()
        chunking = ChunkingConfig(
            enabled=True,
            is_free_tier=False,
            chunk_duration_minutes=60,
            overlap_seconds=60,
        )
        bridge.save_settings(
            {
                "api_key": "test-key-123",
                "selected_model": "gemini-2.5-flash",
                "output_language": "en",
                "chunking": chunking.model_dump(mode="json"),
            }
        )

        # Create a matching checkpoint file (trim_silence defaults to True)
        fingerprint = _compute_session_fingerprint(
            audio_file,
            "gemini-2.5-flash",
            chunking,
            "en",
            trim_silence=True,
        )
        ckpt_path = ckpt_dir / f"{fingerprint}.json"
        ckpt_path.write_text(
            SessionCheckpoint(
                fingerprint=fingerprint,
                source_name=audio_file.name,
                total_chunks=3,
                entries={
                    1: ChunkCheckpointEntry(
                        index=1,
                        start_label="00:00:00",
                        end_label="01:00:00",
                        transcript="Opening",
                    )
                },
            ).model_dump_json(),
            encoding="utf-8",
        )

        mock_window = MagicMock()
        mock_window.create_file_dialog.return_value = [str(audio_file)]
        bridge.set_window(mock_window)

        browse_res = bridge.browse_input("file")
        assert browse_res["preflight"]["estimated_cost"] is not None
        assert browse_res["preflight"]["files"][0]["checkpoint"]["completed_chunks"] == 1

        # Running guard blocks discard_checkpoint
        bridge._is_running = True
        assert bridge.discard_checkpoint(str(audio_file))["ok"] is False
        bridge._is_running = False

        # Discard removes file and refreshes pre-flight
        discard_res = bridge.discard_checkpoint(str(audio_file))
        assert discard_res["ok"] is True
        assert discard_res["deleted"] is True
        assert not ckpt_path.exists()
        assert discard_res["preflight"]["files"][0]["checkpoint"] is None

        # Second discard reports deleted=False
        second_discard = bridge.discard_checkpoint(str(audio_file))
        assert second_discard["ok"] is True
        assert second_discard["deleted"] is False

        # Verify output_costs populated on Paid Tier and hidden on Free Tier
        emitted: list[tuple[str, dict[str, object]]] = []
        monkeypatch.setattr(
            bridge,
            "_emit_js",
            lambda name, payload: emitted.append((name, payload)),
        )
        usage = TokenUsage(
            prompt_tokens=200_000,
            candidates_tokens=20_000,
            thoughts_tokens=5_000,
            total_tokens=225_000,
        )

        async def _worker_with_usage(
            _pipeline: TranscriptionPipeline,
            _on_progress: object,
        ) -> BatchSummary:
            return BatchSummary(
                processed=1,
                results=[
                    FileResult(
                        source_path=audio_file,
                        output_path=notes_file,
                        usage=usage,
                    )
                ],
                usage=usage,
            )

        # Free Tier run hides costs
        bridge.set_api_plan(True)
        bridge._run_coro(bridge._execute_background_task(_worker_with_usage))
        free_finished = [payload for name, payload in emitted if name == "run_finished"][-1]
        assert free_finished["output_costs"] == {}
        assert bridge._serialize_config_state()["output_costs"] == {}
        assert bridge.read_notes_file(str(notes_file))["estimated_cost"] is None

        # Paid Tier run populates output_costs across state, run_finished, and read_notes_file
        bridge.set_api_plan(False)
        bridge._run_coro(bridge._execute_background_task(_worker_with_usage))
        paid_finished = [payload for name, payload in emitted if name == "run_finished"][-1]
        paid_costs = paid_finished["output_costs"]
        assert isinstance(paid_costs, dict)
        assert str(notes_file) in paid_costs
        assert bridge._serialize_config_state()["output_costs"] == paid_costs
        note_read = bridge.read_notes_file(str(notes_file))
        assert note_read["estimated_cost"] == paid_costs[str(notes_file)]

        # Switching back to Free Tier clears stale Paid Tier costs
        bridge.set_api_plan(True)
        assert bridge._serialize_config_state()["output_costs"] == {}
        assert bridge.read_notes_file(str(notes_file))["estimated_cost"] is None
    finally:
        bridge.shutdown()


def test_bridge_select_input_path_auto_detect_and_events(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """select_input_path must auto-detect file vs folder, guard errors, and emit JS events."""
    session_dir = tmp_path / "campaign_folder"
    session_dir.mkdir()
    audio_file = session_dir / "ep01.mp3"
    audio_file.write_bytes(b"MP3")
    notes_file = session_dir / "ep01_notes.md"
    notes_file.write_text("# Ep 01", encoding="utf-8")
    unsupported_file = session_dir / "notes.txt"
    unsupported_file.write_text("not audio", encoding="utf-8")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=900.0)
    mock_client = MagicMock(spec=GeminiClient)
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
    )
    try:
        bridge.get_initial_state()
        emitted: list[tuple[str, dict[str, object]]] = []
        monkeypatch.setattr(
            bridge,
            "_emit_js",
            lambda name, payload: emitted.append((name, payload)),
        )

        # Single file auto-detects "file", emits input_loading first, detects existing notes
        file_res = bridge.select_input_path(str(audio_file), emit_event=True)
        assert file_res["ok"] is True
        assert file_res["input_mode"] == "file"
        assert file_res["selected_input_path"] == str(audio_file)
        assert file_res["existing_notes_path"] == str(notes_file)
        assert file_res["preflight"]["pending_files"] == 1
        assert bridge._config.last_input_dir == str(session_dir)
        assert emitted[-2][0] == "input_loading"
        assert emitted[-2][1]["input_mode"] == "file"
        assert emitted[-1][0] == "input_selected"
        assert emitted[-1][1]["input_mode"] == "file"

        # Directory auto-detects "folder" and updates last_input_dir
        dir_res = bridge.select_input_path(str(session_dir), emit_event=True)
        assert dir_res["ok"] is True
        assert dir_res["input_mode"] == "folder"
        assert dir_res["existing_notes_path"] is None
        assert dir_res["preflight"]["is_batch"] is True
        assert bridge._config.last_input_dir == str(session_dir)
        assert emitted[-1][0] == "input_selected"
        assert emitted[-1][1]["input_mode"] == "folder"

        # Unsupported extension -> error_code="unsupported_format" + input_error event
        bad_ext = bridge.select_input_path(str(unsupported_file), emit_event=True)
        assert bad_ext["ok"] is False
        assert bad_ext["error_code"] == "unsupported_format"
        assert emitted[-1][0] == "input_error"

        # Missing / empty path -> error_code="path_not_found" + input_error event
        missing = bridge.select_input_path(str(tmp_path / "ghost.mp3"), emit_event=True)
        assert missing["ok"] is False
        assert missing["error_code"] == "path_not_found"
        assert emitted[-1][0] == "input_error"

        empty = bridge.select_input_path("   ", emit_event=True)
        assert empty["ok"] is False
        assert empty["error_code"] == "path_not_found"
        assert emitted[-1][0] == "input_error"

        # Active run blocks input change
        bridge._is_running = True
        running = bridge.select_input_path(str(audio_file), emit_event=True)
        assert running["ok"] is False
        assert running["error_code"] == "run_in_progress"
        assert emitted[-1][0] == "input_error"
        bridge._is_running = False
    finally:
        bridge.shutdown()


def test_attach_drag_and_drop_registers_dom_handlers_and_routes_drops(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """attach_drag_and_drop should bind DOM handlers safely and forward valid drops."""

    class _FakeEventSlot:
        def __init__(self) -> None:
            self.handlers: list[object] = []

        def __iadd__(self, handler: object) -> _FakeEventSlot:
            self.handlers.append(handler)
            return self

    audio_file = tmp_path / "dropped.m4a"
    audio_file.write_bytes(b"M4A")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=600.0)
    mock_client = MagicMock(spec=GeminiClient)
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
    )
    try:
        bridge.get_initial_state()
        emitted: list[tuple[str, dict[str, object]]] = []
        monkeypatch.setattr(
            bridge,
            "_emit_js",
            lambda name, payload: emitted.append((name, payload)),
        )

        dom_events = SimpleNamespace(
            dragenter=_FakeEventSlot(),
            dragover=_FakeEventSlot(),
            drop=_FakeEventSlot(),
        )
        loaded_slot = _FakeEventSlot()
        fake_window = SimpleNamespace(
            events=SimpleNamespace(loaded=loaded_slot),
            dom=SimpleNamespace(document=SimpleNamespace(events=dom_events)),
        )

        attach_drag_and_drop(fake_window, bridge)  # type: ignore[arg-type]
        assert len(loaded_slot.handlers) == 1
        on_loaded = loaded_slot.handlers[0]
        assert callable(on_loaded)
        on_loaded()

        for slot in (dom_events.dragenter, dom_events.dragover, dom_events.drop):
            assert len(slot.handlers) == 1
            handler = slot.handlers[0]
            assert isinstance(handler, DOMEventHandler)
            assert handler.prevent_default is True
            assert handler.stop_propagation is True

        drop_handler = dom_events.drop.handlers[0]
        assert isinstance(drop_handler, DOMEventHandler)

        # Missing pywebviewFullPath is safely ignored
        drop_handler.callback({"dataTransfer": {"files": [{"name": "dropped.m4a"}]}})
        assert emitted == []

        # Valid dropped file triggers auto-detected input selection event
        drop_handler.callback(
            {"dataTransfer": {"files": [{"pywebviewFullPath": str(audio_file)}]}}
        )
        assert len(emitted) == 2
        assert emitted[0][0] == "input_loading"
        assert emitted[1][0] == "input_selected"
        assert emitted[1][1]["input_mode"] == "file"
        assert emitted[1][1]["selected_input_path"] == str(audio_file)

        # window.dom = None exits cleanly without raising
        no_dom_loaded = _FakeEventSlot()
        no_dom_window = SimpleNamespace(
            events=SimpleNamespace(loaded=no_dom_loaded),
            dom=None,
        )
        attach_drag_and_drop(no_dom_window, bridge)  # type: ignore[arg-type]
        no_dom_cb = no_dom_loaded.handlers[0]
        assert callable(no_dom_cb)
        no_dom_cb()
    finally:
        bridge.shutdown()


def test_bridge_open_external_url_clear_input_and_autosave_guardrails(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bridge should guard external URLs, clear input safely, and skip redundant work."""
    audio_file = tmp_path / "session.mp3"
    audio_file.write_bytes(b"MP3")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=600.0)
    mock_client = MagicMock(spec=GeminiClient)
    mock_client.list_generate_content_models = AsyncMock(return_value=[])
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
    )
    try:
        bridge.get_initial_state()

        # open_external_url delegation (valid and unsafe scheme)
        opened_urls: list[str] = []
        monkeypatch.setattr("src.ui.bridge.open_external_url", opened_urls.append)
        assert bridge.open_external_url("https://aistudio.google.com/apikey") == {"ok": True}
        assert opened_urls == ["https://aistudio.google.com/apikey"]

        monkeypatch.undo()
        bad_url = bridge.open_external_url("javascript:alert(1)")
        assert bad_url["ok"] is False
        assert "http" in bad_url["error"].lower()

        # Select file, verify clear_input guard while running and clearing when idle
        assert bridge.select_input_path(str(audio_file))["ok"] is True
        assert converter.get_audio_duration.await_count == 1

        # skip_model_refresh=True must NOT call list_generate_content_models
        # and editing only api_key / chunk_prompt must NOT re-probe audio duration
        res = bridge.save_settings(
            {
                "api_key": "typing-key-prefix",
                "selected_model": "",
                "chunk_prompt": "Updated prompt {party_info}",
                "skip_model_refresh": True,
            }
        )
        assert res["ok"] is True
        assert res["models_result"] is None
        mock_client.list_generate_content_models.assert_not_awaited()
        assert converter.get_audio_duration.await_count == 1

        # Changing a preflight-affecting field DOES refresh preflight
        res_model = bridge.save_settings(
            {
                "api_key": "typing-key-prefix",
                "selected_model": "gemini-4-hydrogen",
                "chunk_prompt": "Updated prompt {party_info}",
                "skip_model_refresh": True,
            }
        )
        assert res_model["ok"] is True
        assert converter.get_audio_duration.await_count == 2

        bridge._is_running = True
        blocked = bridge.clear_input()
        assert blocked["ok"] is False
        assert blocked["error_code"] == "run_in_progress"
        bridge._is_running = False

        cleared = bridge.clear_input()
        assert cleared == {
            "ok": True,
            "input_mode": "file",
            "selected_input_path": "",
            "preflight": None,
        }
    finally:
        bridge.shutdown()


def test_bridge_run_finished_refreshes_preflight_with_checkpoint(
    tmp_path: Path,
    tmp_config_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_finished after cancel must refresh preflight asynchronously with checkpoint state."""
    ckpt_dir = tmp_path / "ckpts"
    ckpt_dir.mkdir()
    audio_file = tmp_path / "interrupted.mp3"
    audio_file.write_bytes(b"MP3")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=10800.0)
    mock_client = MagicMock(spec=GeminiClient)
    mock_client.get_model_info = AsyncMock(return_value=None)

    bridge = DesktopBridge(
        config_manager=ConfigManager(config_dir=tmp_config_dir),
        audio_converter=converter,
        gemini_client_factory=lambda _: mock_client,
        checkpoint_dir=ckpt_dir,
        audio_cache_dir=tmp_path / "audio_cache",
    )
    try:
        bridge.get_initial_state()
        chunking = ChunkingConfig(
            enabled=True,
            is_free_tier=False,
            chunk_duration_minutes=60,
            overlap_seconds=60,
        )
        bridge.save_settings(
            {
                "api_key": "test-key-123",
                "selected_model": "gemini-4-hydrogen",
                "output_language": "en",
                "trim_silence": True,
                "chunking": chunking.model_dump(mode="json"),
            }
        )
        assert bridge.select_input_path(str(audio_file))["ok"] is True

        emitted: list[tuple[str, dict[str, object]]] = []
        monkeypatch.setattr(
            bridge,
            "_emit_js",
            lambda name, payload: emitted.append((name, payload)),
        )

        fingerprint = _compute_session_fingerprint(
            audio_file,
            "gemini-4-hydrogen",
            chunking,
            "en",
            trim_silence=True,
        )

        async def _cancelled_worker_saving_checkpoint(
            _pipeline: TranscriptionPipeline,
            _on_progress: object,
        ) -> BatchSummary:
            (ckpt_dir / f"{fingerprint}.json").write_text(
                SessionCheckpoint(
                    fingerprint=fingerprint,
                    source_name=audio_file.name,
                    total_chunks=3,
                    entries={
                        1: ChunkCheckpointEntry(
                            index=1,
                            start_label="00:00:00",
                            end_label="01:00:00",
                            transcript="Chunk 1 transcript",
                        )
                    },
                ).model_dump_json(),
                encoding="utf-8",
            )
            return BatchSummary(processed=0, skipped=0, failed=0, cancelled=True)

        bridge._run_coro(bridge._execute_background_task(_cancelled_worker_saving_checkpoint))
        finished = [payload for name, payload in emitted if name == "run_finished"][-1]
        preflight = finished["preflight"]
        assert isinstance(preflight, dict)
        assert preflight["files"][0]["checkpoint"]["completed_chunks"] == 1
        assert preflight["files"][0]["checkpoint"]["total_chunks"] == 3
    finally:
        bridge.shutdown()
