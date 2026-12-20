"""Unit tests for pre-flight queue inspection and Gemini token/context warnings."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from src.core.audio_converter import AudioConverter
from src.core.config_manager import ChunkingConfig
from src.core.gemini_client import ModelInfo
from src.core.pipeline import (
    ChunkCheckpointEntry,
    SessionCheckpoint,
    _compute_session_fingerprint,
    discard_checkpoint,
)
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
    assert report.total_estimated_requests == 2  # 1 audio call + 1 Phase 2 summary call
    assert report.model_input_token_limit == 300_000
    assert report.files[0].will_skip is True
    assert report.files[1].exceeds_model_context is True
    assert report.files[1].exceeds_free_tier_tpm is True
    assert len(report.warnings) == 2
    assert report.warning_codes == ["exceeds_model_context", "exceeds_free_tier_tpm"]
    assert report.estimated_cost is None

    # With overwrite + 60m chunking enabled: 2 pending files ((1 + 1) + (3 + 1) = 6)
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
    assert chunked_report.total_estimated_requests == 6
    assert chunked_report.warnings == []
    assert chunked_report.warning_codes == []
    assert chunked_report.estimated_cost is None


async def test_preflight_paid_tier_cost_and_checkpoint_attachment(tmp_path: Path) -> None:
    """Pre-flight should attach Paid Tier costs and matching chunk checkpoints."""
    audio_file = tmp_path / "long_session.mp3"
    audio_file.write_bytes(b"MP3")
    ckpt_dir = tmp_path / "ckpts"
    ckpt_dir.mkdir()

    chunking = ChunkingConfig(
        enabled=True,
        is_free_tier=False,
        chunk_duration_minutes=60,
        overlap_seconds=60,
    )
    model_id = "gemini-2.5-flash"
    fingerprint = _compute_session_fingerprint(
        audio_file,
        model_id,
        chunking,
        "it",
        trim_silence=True,
    )
    ckpt = SessionCheckpoint(
        fingerprint=fingerprint,
        source_name=audio_file.name,
        total_chunks=3,
        entries={
            1: ChunkCheckpointEntry(
                index=1,
                start_label="00:00:00",
                end_label="01:00:00",
                transcript="Part 1",
            )
        },
    )
    (ckpt_dir / f"{fingerprint}.json").write_text(ckpt.model_dump_json(), encoding="utf-8")

    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=10800.0)

    paid_report = await inspect_input_target(
        audio_file,
        chunking=chunking,
        model_id=model_id,
        output_language="it",
        trim_silence=True,
        checkpoint_dir=ckpt_dir,
        audio_converter=converter,
    )
    assert paid_report.model_id == model_id
    assert paid_report.estimated_cost is not None
    assert paid_report.estimated_cost.is_approximate is True
    assert paid_report.estimated_cost.estimated_usd > 0
    assert paid_report.files[0].checkpoint is not None
    assert paid_report.files[0].checkpoint.completed_chunks == 1
    assert paid_report.files[0].checkpoint.total_chunks == 3

    # After discarding checkpoint, pre-flight should report checkpoint=None
    assert (
        discard_checkpoint(
            audio_file,
            model=model_id,
            chunking=chunking,
            output_language="it",
            trim_silence=True,
            checkpoint_dir=ckpt_dir,
        )
        is True
    )
    converter.get_audio_duration = AsyncMock(return_value=10800.0)
    cleared_report = await inspect_input_target(
        audio_file,
        chunking=chunking,
        model_id=model_id,
        output_language="it",
        trim_silence=True,
        checkpoint_dir=ckpt_dir,
        audio_converter=converter,
    )
    assert cleared_report.files[0].checkpoint is None

    # All-skipped batch on Paid Tier should yield estimated_cost=None
    folder = tmp_path / "skipped_batch"
    folder.mkdir()
    skipped_audio = folder / "done.mp3"
    skipped_audio.write_bytes(b"MP3")
    (folder / "done_notes.md").write_text("Existing", encoding="utf-8")
    converter.get_audio_duration = AsyncMock(return_value=3600.0)
    skipped_report = await inspect_input_target(
        folder,
        overwrite_existing=False,
        chunking=chunking,
        model_id=model_id,
        checkpoint_dir=ckpt_dir,
        audio_converter=converter,
    )
    assert skipped_report.pending_files == 0
    assert skipped_report.estimated_cost is None
