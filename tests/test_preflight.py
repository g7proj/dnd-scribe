"""Unit tests for pre-flight queue inspection and Gemini token/context warnings."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from src.core.audio_converter import AudioConverter
from src.core.config_manager import ChunkingConfig
from src.core.gemini_client import ModelInfo
from src.core.preflight import inspect_input_target


async def test_preflight_batch_skip_overwrite_and_api_limits(tmp_path: Path) -> None:
    """Pre-flight should compute skip/pending counts, request counts, and API warnings."""
    folder = tmp_path / "campaign"
    folder.mkdir()
    s1 = folder / "session_01.mp3"
    s2 = folder / "session_02.m4a"
    s1.write_bytes(b"1")
    s2.write_bytes(b"2")
    (folder / "session_01_notes.md").write_text("Done already", encoding="utf-8")

    converter = MagicMock(spec=AudioConverter)
    # s1: 30m (1800s), s2: 3h (10800s -> ~345.6K audio tokens, > 250K Free Tier)
    converter.get_audio_duration = AsyncMock(side_effect=[1800.0, 10800.0])

    model_info = ModelInfo(
        id="gemini-4-hydrogen",
        name="models/gemini-4-hydrogen",
        display_name="Gemini 4 Hydrogen",
        input_token_limit=300_000,
        output_token_limit=65_536,
    )

    report = await inspect_input_target(
        folder,
        overwrite_existing=False,
        chunking=ChunkingConfig(enabled=False),
        model_info=model_info,
        audio_converter=converter,
    )

    assert report.total_files == 2
    assert report.skipped_files == 1
    assert report.pending_files == 1
    assert report.total_estimated_requests == 1
    assert report.model_input_token_limit == 300_000
    assert report.files[0].will_skip is True
    assert report.files[1].exceeds_model_context is True
    assert report.files[1].exceeds_free_tier_tpm is True
    assert len(report.warnings) == 2

    # With overwrite + 60m chunking enabled: 2 pending files (1 chunk + 3 chunks+1 synthesis = 5)
    converter.get_audio_duration = AsyncMock(side_effect=[1800.0, 10800.0])
    chunked_report = await inspect_input_target(
        folder,
        overwrite_existing=True,
        chunking=ChunkingConfig(enabled=True, chunk_duration_minutes=60, overlap_seconds=60),
        model_info=model_info,
        audio_converter=converter,
    )
    assert chunked_report.skipped_files == 0
    assert chunked_report.pending_files == 2
    assert chunked_report.total_estimated_requests == 5  # 1 + (3 chunks + 1 synthesis)
    assert chunked_report.warnings == []
