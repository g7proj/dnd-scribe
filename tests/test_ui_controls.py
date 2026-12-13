"""Unit tests verifying detached Flet UI controls update safely."""

from __future__ import annotations

from pathlib import Path

from src.core.config_manager import CampaignPreset, ChunkingConfig, PartyMember
from src.core.gemini_client import ModelInfo
from src.core.pipeline import PipelineStage, ProgressEvent
from src.ui.components.log_panel import LogPanel
from src.ui.components.roster_table import RosterTable
from src.ui.views.main_view import MainView
from src.ui.views.settings_drawer import SettingsDrawer


async def _noop_async(*_args: object) -> None:
    return None


def _noop_sync(*_args: object) -> None:
    return None


def test_settings_drawer_detached_updates_and_model_state() -> None:
    """SettingsDrawer methods must not raise RuntimeError when detached from a Page."""
    drawer = SettingsDrawer(
        on_save_settings=_noop_async,
        on_refresh_models=_noop_async,
        on_toggle_preview_models=_noop_sync,
        on_close=_noop_async,
    )
    assert drawer.has_loaded_models is False
    assert drawer.show_preview_models is False

    drawer.load_values(
        api_key="AIzaSyTestKey1234",
        selected_model="",
        system_prompt="Custom prompt {party_info}",
        show_preview_models=True,
        chunking=ChunkingConfig(
            enabled=True,
            chunk_duration_minutes=45,
            overlap_seconds=60,
            request_delay_seconds=65,
        ),
    )
    assert drawer.show_preview_models is True
    loaded_chunking = drawer.get_chunking_config()
    assert loaded_chunking.enabled is True
    assert loaded_chunking.chunk_duration_minutes == 45
    assert loaded_chunking.overlap_seconds == 60
    assert loaded_chunking.request_delay_seconds == 65
    drawer.set_loading_models(True, "Fetching...")

    models = [
        ModelInfo(
            id="gemini-2.5-pro",
            name="models/gemini-2.5-pro",
            display_name="Gemini 2.5 Pro",
        ),
        ModelInfo(
            id="gemini-2.5-flash",
            name="models/gemini-2.5-flash",
            display_name="Gemini 2.5 Flash",
        ),
    ]
    drawer.set_models(models)
    assert drawer.has_loaded_models is True

    drawer.set_loading_models(False, "Loaded 2 models.")
    assert drawer.has_loaded_models is True

    drawer.set_loading_models(False, "Auth error", is_error=True)
    assert drawer.has_loaded_models is False


def test_main_view_roster_and_log_panel_detached_updates(
    sample_members: list[PartyMember],
) -> None:
    """MainView, RosterTable, and LogPanel must tolerate updates before page mount."""
    roster = RosterTable(
        on_select_preset=_noop_sync,
        on_save_preset=_noop_sync,
        on_delete_preset=_noop_sync,
    )
    log_panel = LogPanel()
    main_view = MainView(
        roster_table=roster,
        log_panel=log_panel,
        on_open_settings=_noop_async,
        on_browse_input=_noop_async,
        on_start_processing=_noop_async,
        on_cancel_processing=_noop_sync,
    )

    preset = CampaignPreset(name="Waterdeep", members=sample_members)
    roster.load_state(presets=[preset], active_preset="Waterdeep", members=sample_members)
    assert len(roster.get_members()) == len(sample_members)

    main_view.set_selected_model_label("gemini-2.5-pro")
    main_view.set_selected_input_path("C:/sessions/s01.m4a")
    main_view.set_running(True)
    main_view.set_running(False)

    log_panel.handle_event(
        ProgressEvent(
            stage=PipelineStage.COMPLETED,
            message="Done",
            file_path=Path("session_01.m4a"),
            file_index=1,
            total_files=1,
            progress=1.0,
        )
    )
    log_panel.set_idle()
    log_panel.clear()
