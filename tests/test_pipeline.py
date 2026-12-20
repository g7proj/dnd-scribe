"""Unit tests for the async transcription pipeline."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.audio_converter import AudioChunk, AudioConverter
from src.core.config_manager import ChunkingConfig, PartyMember
from src.core.exceptions import AudioConversionError, DnDScribeError, RateLimitError
from src.core.gemini_client import GeminiClient
from src.core.pipeline import (
    MAX_CACHED_AUDIO_FILES,
    ChunkCheckpointEntry,
    PipelineStage,
    ProgressEvent,
    SessionCheckpoint,
    TranscriptionPipeline,
    _compute_session_fingerprint,
    _prune_audio_cache,
    discard_checkpoint,
    discover_audio_files,
    get_output_markdown_path,
    inspect_checkpoint,
)


def test_discover_audio_files_single_and_folder(tmp_path: Path) -> None:
    """discover_audio_files should handle single files, directories, and invalid paths."""
    folder = tmp_path / "campaign"
    folder.mkdir()
    (folder / "b_session.mp3").write_bytes(b"1")
    (folder / "a_session.ogg").write_bytes(b"2")
    (folder / "notes.md").write_text("ignore", encoding="utf-8")

    found = discover_audio_files(folder)
    assert [p.name for p in found] == ["a_session.ogg", "b_session.mp3"]
    assert discover_audio_files(folder / "b_session.mp3") == [folder / "b_session.mp3"]

    with pytest.raises(AudioConversionError):
        discover_audio_files(tmp_path / "does_not_exist")

    with pytest.raises(AudioConversionError):
        discover_audio_files(folder / "notes.md")


async def test_pipeline_single_file_writes_notes_and_cleans_up(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Single-file pipeline should convert, generate *_notes.md, and delete remote file."""
    created_temp_dirs: list[Path] = []

    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        created_temp_dirs.append(output_dir)
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    events: list[ProgressEvent] = []
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-2.5-pro",
        chunk_prompt_template="Roster:\n{party_info}",
        summary_prompt_template="Summary:\n{party_info}",
        party_members=sample_members,
        on_progress=events.append,
    )

    expected_md = get_output_markdown_path(sample_audio_file)
    assert summary.processed == 1
    assert summary.skipped == 0
    assert summary.failed == 0
    assert expected_md.is_file()
    output_text = expected_md.read_text(encoding="utf-8")
    assert "## 1. Structured Session Summary" in output_text
    assert "## 2. Cleaned Diarized Transcript" in output_text
    assert "Session 1 Notes" in output_text
    mock_genai_client.files.delete.assert_called_once_with(name="files/abc123")
    assert created_temp_dirs and not created_temp_dirs[0].exists()
    assert any(e.stage == PipelineStage.COMPLETED for e in events)


async def test_pipeline_batch_skips_existing_notes(
    tmp_path: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Batch mode must skip recordings that already have a *_notes.md output."""
    batch_dir = tmp_path / "batch"
    batch_dir.mkdir()
    done_audio = batch_dir / "session_01.wav"
    new_audio = batch_dir / "session_02.aac"
    done_audio.write_bytes(b"WAV")
    new_audio.write_bytes(b"AAC")
    (batch_dir / "session_01_notes.md").write_text("Existing notes", encoding="utf-8")

    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    summary = await pipeline.run(
        batch_dir,
        model="gemini-2.5-pro",
        chunk_prompt_template="Roster:\n{party_info}",
        summary_prompt_template="Summary:\n{party_info}",
        party_members=sample_members,
    )

    assert summary.skipped == 1
    assert summary.processed == 1
    assert summary.failed == 0
    converter.convert_to_mono_mp3.assert_awaited_once()
    assert (batch_dir / "session_02_notes.md").is_file()


async def test_pipeline_cleans_up_remote_file_on_generation_failure(
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Remote Gemini files and temp MP3s must still be cleaned up if generation fails."""
    mock_genai_client.models.generate_content.side_effect = RuntimeError("Server exploded")

    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-2.5-pro",
        chunk_prompt_template="{party_info}",
        party_members=sample_members,
    )

    assert summary.failed == 1
    assert summary.processed == 0
    mock_genai_client.files.delete.assert_called_once_with(name="files/abc123")


async def test_pipeline_halts_batch_on_rate_limit_and_handles_cancel(
    tmp_path: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """RateLimitError should propagate to halt batch; cancel_event should stop gracefully."""
    batch_dir = tmp_path / "batch_rate"
    batch_dir.mkdir()
    (batch_dir / "s1.mp3").write_bytes(b"1")
    (batch_dir / "s2.mp3").write_bytes(b"2")

    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)

    class MockRateLimitError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"

    mock_genai_client.models.generate_content.side_effect = MockRateLimitError(
        "Quota exceeded"
    )
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    no_retry_cfg = ChunkingConfig(enabled=False, max_rate_limit_retries=0)
    with pytest.raises(RateLimitError):
        await pipeline.run(
            batch_dir,
            model="gemini-2.5-pro",
            chunk_prompt_template="{party_info}",
            party_members=sample_members,
            chunking=no_retry_cfg,
        )

    cancel_event = asyncio.Event()
    cancel_event.set()
    summary = await pipeline.run(
        batch_dir,
        model="gemini-2.5-pro",
        chunk_prompt_template="{party_info}",
        party_members=sample_members,
        cancel_event=cancel_event,
    )
    assert summary.cancelled is True
    assert summary.processed == 0


async def test_pipeline_chunked_map_reduce_and_resume(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Chunked run should stitch transcripts, synthesize summary, clean files, and resume."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    async def fake_split(
        mp3_path: Path,
        output_dir: Path,
        **_kwargs: object,
    ) -> list[AudioChunk]:
        output_dir.mkdir(parents=True, exist_ok=True)
        p1 = output_dir / "part_01.mp3"
        p2 = output_dir / "part_02.mp3"
        p1.write_bytes(b"P1")
        p2.write_bytes(b"P2")
        return [
            AudioChunk(
                index=1,
                total_chunks=2,
                path=p1,
                start_seconds=0.0,
                content_start_seconds=0.0,
                end_seconds=3600.0,
            ),
            AudioChunk(
                index=2,
                total_chunks=2,
                path=p2,
                start_seconds=3540.0,
                content_start_seconds=3600.0,
                end_seconds=7200.0,
            ),
        ]

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    converter.split_mp3_into_chunks = AsyncMock(side_effect=fake_split)

    class DailyLimitError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"

    # First run: chunk 1 succeeds with usage metadata, chunk 2 hits daily RPD quota
    mock_genai_client.models.generate_content.side_effect = [
        SimpleNamespace(
            text="**[Denis / Resner]:** Hail, Eldrin!",
            usage_metadata=SimpleNamespace(
                prompt_token_count=1000,
                candidates_token_count=200,
                thoughts_token_count=50,
                total_token_count=1250,
            ),
        ),
        DailyLimitError("Requests per day quota exceeded (RPD)"),
    ]

    ckpt_dir = tmp_path / "ckpts"
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=ckpt_dir,
    )
    chunk_cfg = ChunkingConfig(
        enabled=True,
        is_free_tier=True,
        chunk_duration_minutes=60,
        overlap_seconds=60,
        request_delay_seconds=0,
        max_rate_limit_retries=2,
    )

    with pytest.raises(RateLimitError):
        await pipeline.run(
            sample_audio_file,
            model="gemini-4-hydrogen",
            chunk_prompt_template="Roster:\n{party_info}",
            summary_prompt_template="Summary:\n{party_info}",
            party_members=sample_members,
            chunking=chunk_cfg,
        )

    assert len(list(ckpt_dir.glob("*.json"))) == 1
    assert mock_genai_client.files.delete.call_count == 2

    # Second run: chunk 1 is resumed from checkpoint, chunk 2 + Phase 2 global summary run!
    captured_prompts: list[str] = []

    def generate_resume(*, model: str, contents: object, **_kwargs: object) -> SimpleNamespace:
        prompt_text = str(contents[-1]) if isinstance(contents, list) else str(contents)
        captured_prompts.append(prompt_text)
        if len(captured_prompts) == 1:
            return SimpleNamespace(
                text="**[Zac / Speranza]:** Watch the traps!",
                usage_metadata=SimpleNamespace(
                    prompt_token_count=900,
                    candidates_token_count=180,
                    thoughts_token_count=20,
                    total_token_count=1100,
                ),
            )
        return SimpleNamespace(
            text="## 1. Structured Session Summary\n- Met Eldrin and entered vault.",
            usage_metadata=SimpleNamespace(
                prompt_token_count=400,
                candidates_token_count=120,
                thoughts_token_count=80,
                total_token_count=600,
            ),
        )

    mock_genai_client.models.generate_content.side_effect = generate_resume
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="Roster:\n{party_info}",
        summary_prompt_template="Summary:\n{party_info}",
        party_members=sample_members,
        chunking=chunk_cfg,
    )

    assert summary.processed == 1
    assert summary.usage.prompt_tokens == 2300
    assert summary.usage.candidates_tokens == 500
    assert summary.usage.thoughts_tokens == 150
    assert summary.usage.total_tokens == 2950
    assert len(captured_prompts) == 2  # Chunk 2 + Phase 2 Summary (Chunk 1 skipped via checkpoint!)
    assert "Hail, Eldrin!" in captured_prompts[0]
    assert "Hail, Eldrin!" in captured_prompts[1]
    assert "Watch the traps!" in captured_prompts[1]
    assert list(ckpt_dir.glob("*.json")) == []  # Checkpoint cleaned up on completion

    output_text = get_output_markdown_path(sample_audio_file).read_text(encoding="utf-8")
    assert "total=" not in output_text.lower()
    assert output_text.count("## 1. Structured Session Summary") == 1
    assert output_text.count("## 2. Cleaned Diarized Transcript") == 1
    assert "### Part " not in output_text
    assert "Met Eldrin and entered vault." in output_text
    assert "**[Denis / Resner]:** Hail, Eldrin!" in output_text
    assert "**[Zac / Speranza]:** Watch the traps!" in output_text


async def test_pipeline_retries_transient_rate_limit(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Transient per-minute 429 should retry and succeed without failing the session."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)

    class TransientLimitError(Exception):
        code = 429
        status = "RESOURCE_EXHAUSTED"

    mock_genai_client.models.generate_content.side_effect = [
        TransientLimitError("Per-minute TPM limit exceeded"),
        SimpleNamespace(text="**[Denis / Resner]:** Recovered transcript line."),
        SimpleNamespace(text="## 1. Structured Session Summary\n- Success after retry."),
    ]
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=tmp_path / "ckpts_retry",
    )

    # Short file with chunking disabled/enabled (0s delay patched for instant test)
    chunk_cfg = ChunkingConfig(
        enabled=False,
        request_delay_seconds=0,
        max_rate_limit_retries=1,
    )
    # Note: when enabled=False, single-file mode uses chunking=None/0 retries unless enabled;
    # test with chunking.enabled=True and a short <= 60m single-chunk file:
    converter.split_mp3_into_chunks = AsyncMock(
        return_value=[
            AudioChunk(
                index=1,
                total_chunks=1,
                path=tmp_path / "dummy.mp3",
                start_seconds=0.0,
                content_start_seconds=0.0,
                end_seconds=1200.0,
            )
        ]
    )
    chunk_cfg = chunk_cfg.model_copy(update={"enabled": True})
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        summary_prompt_template="{party_info}",
        party_members=sample_members,
        chunking=chunk_cfg,
    )

    assert summary.processed == 1
    assert "Success after retry." in get_output_markdown_path(sample_audio_file).read_text(
        encoding="utf-8"
    )


async def test_pipeline_retries_transient_503_unavailable(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Transient 503 UNAVAILABLE errors should back off, retry, and reuse active upload."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)

    class UnavailableError(Exception):
        code = 503
        status = "UNAVAILABLE"

    mock_genai_client.models.generate_content.side_effect = [
        UnavailableError("Model experiencing high demand"),
        UnavailableError("Still busy"),
        SimpleNamespace(text="**[Gianluca - DM]:** Success after 503 backoff."),
        SimpleNamespace(text="## 1. Structured Session Summary\n- Summary complete."),
    ]
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=tmp_path / "ckpts_503",
        transient_retry_delays=(0.01, 0.01, 0.01),
    )

    events: list[ProgressEvent] = []
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        party_members=sample_members,
        on_progress=events.append,
    )

    assert summary.processed == 1
    assert mock_genai_client.files.upload.call_count == 1
    assert mock_genai_client.files.delete.call_count == 1
    assert any(
        e.stage == PipelineStage.WAITING and "503" in e.message for e in events
    )
    assert "Success after 503 backoff." in get_output_markdown_path(
        sample_audio_file
    ).read_text(encoding="utf-8")


async def test_pipeline_paid_tier_skips_cooldown_between_chunks(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Paid Tier (is_free_tier=False) should run chunks back-to-back with 0s cooldown."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    async def fake_split(
        mp3_path: Path,
        output_dir: Path,
        **_kwargs: object,
    ) -> list[AudioChunk]:
        output_dir.mkdir(parents=True, exist_ok=True)
        p1 = output_dir / "part_01.mp3"
        p2 = output_dir / "part_02.mp3"
        p1.write_bytes(b"P1")
        p2.write_bytes(b"P2")
        return [
            AudioChunk(
                index=1,
                total_chunks=2,
                path=p1,
                start_seconds=0.0,
                content_start_seconds=0.0,
                end_seconds=3600.0,
            ),
            AudioChunk(
                index=2,
                total_chunks=2,
                path=p2,
                start_seconds=3540.0,
                content_start_seconds=3600.0,
                end_seconds=7200.0,
            ),
        ]

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    converter.split_mp3_into_chunks = AsyncMock(side_effect=fake_split)
    mock_genai_client.models.generate_content.side_effect = [
        SimpleNamespace(
            text="**[Denis / Resner]:** Part one.\n\n---\n*Fine prima parte (00:00 - 01:00:00)*"
        ),
        SimpleNamespace(
            text="*End of part 1*\n---\n**[Zac / Speranza]:** Part two.\n\n---\n*End of Part 2*"
        ),
        SimpleNamespace(text="## 1. Structured Session Summary\n- Paid tier summary."),
    ]

    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=tmp_path / "ckpts_paid",
    )
    paid_cfg = ChunkingConfig(
        enabled=True,
        is_free_tier=False,
        chunk_duration_minutes=60,
        overlap_seconds=60,
        request_delay_seconds=65,
    )

    events: list[ProgressEvent] = []
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        summary_prompt_template="{party_info}",
        party_members=sample_members,
        chunking=paid_cfg,
        on_progress=events.append,
    )

    assert summary.processed == 1
    assert not any(e.stage == PipelineStage.WAITING for e in events)
    assert any("Paid Tier active: skipping inter-chunk cooldown" in e.message for e in events)
    output_text = get_output_markdown_path(sample_audio_file).read_text(encoding="utf-8")
    assert "Fine prima parte" not in output_text
    assert "End of part" not in output_text
    assert "End of Part 2" not in output_text
    assert "---" not in output_text
    assert "**[Denis / Resner]:** Part one.\n\n**[Zac / Speranza]:** Part two." in output_text


async def test_pipeline_trim_silence_logs_saved_duration_and_tokens(
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """When trim_silence=True, pipeline invokes trimmed conversion and logs token savings."""
    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(side_effect=[3600.0, 3000.0])

    async def fake_convert(
        input_path: Path,
        output_dir: Path,
        *,
        trim_silence: bool = False,
    ) -> Path:
        assert trim_silence is True
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    events: list[ProgressEvent] = []
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        party_members=sample_members,
        trim_silence=True,
        on_progress=events.append,
    )

    assert summary.processed == 1
    assert any(
        "Trimmed long silences:" in e.message and "19,200 audio tokens" in e.message
        for e in events
    )


async def test_pipeline_injects_campaign_glossary_into_prompts(
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Campaign glossary names should reach both Phase 1 and Phase 2 prompts."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    seen_prompts: list[str] = []

    def capture_generate(*, model: str, contents: object, **_kwargs: object) -> SimpleNamespace:
        del model
        prompt_text = str(contents[-1]) if isinstance(contents, list) else str(contents)
        seen_prompts.append(prompt_text)
        if len(seen_prompts) == 1:
            return SimpleNamespace(text="**[Denis / Resner]:** Met Osgel in Tirin.")
        return SimpleNamespace(text="## 1. Structured Session Summary\n- Met Osgel.")

    mock_genai_client.models.generate_content.side_effect = capture_generate
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        party_members=sample_members,
        campaign_glossary="Osgel, Tirin",
    )

    assert summary.processed == 1
    assert len(seen_prompts) == 2
    assert "Osgel, Tirin" in seen_prompts[0]
    assert "Osgel, Tirin" in seen_prompts[1]


async def test_pipeline_uses_separate_phase2_summary_model(
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """When summary_model is set, Phase 1 uses model and Phase 2 uses summary_model."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    called_models: list[str] = []

    def capture_model(*, model: str, contents: object, **_kwargs: object) -> SimpleNamespace:
        del contents
        called_models.append(model)
        if len(called_models) == 1:
            return SimpleNamespace(text="**[Denis / Resner]:** Phase 1 transcript.")
        return SimpleNamespace(text="## 1. Structured Session Summary\n- Phase 2 summary.")

    mock_genai_client.models.generate_content.side_effect = capture_model
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        summary_model="gemini-4-neon",
        party_members=sample_members,
    )

    assert summary.processed == 1
    assert called_models == ["gemini-4-hydrogen", "gemini-4-neon"]


async def test_pipeline_regenerate_summary_preserves_transcript_and_skips_audio(
    tmp_path: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """regenerate_summary must run text-only Phase 2 and preserve transcript verbatim."""
    notes_path = tmp_path / "session_01_notes.md"
    original_transcript = (
        "**[Gianluca - DM]:** The gate opens.\n\n"
        "**[Denis / Resner]:** I step inside."
    )
    notes_path.write_text(
        f"## 1. Structured Session Summary\n- Old summary.\n\n"
        f"## 2. Cleaned Diarized Transcript\n\n{original_transcript}\n",
        encoding="utf-8",
    )

    converter = MagicMock(spec=AudioConverter)
    mock_genai_client.models.generate_content.return_value = SimpleNamespace(
        text="## 1. Structured Session Summary\n- Updated rich summary.",
        usage_metadata=SimpleNamespace(
            prompt_token_count=300,
            candidates_token_count=90,
            thoughts_token_count=40,
            total_token_count=430,
        ),
    )
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(gemini_client=gemini, audio_converter=converter)

    result = await pipeline.regenerate_summary(
        notes_path,
        model="gemini-4-neon",
        party_members=sample_members,
        campaign_glossary="Waterdeep",
        thinking_mode="high",
    )

    assert result.output_path == notes_path
    assert result.usage.total_tokens == 430
    converter.convert_to_mono_mp3.assert_not_called()
    mock_genai_client.files.upload.assert_not_called()
    updated = notes_path.read_text(encoding="utf-8")
    assert "Updated rich summary." in updated
    assert "Old summary." not in updated
    assert original_transcript in updated

    bad_notes = tmp_path / "bad_notes.md"
    bad_notes.write_text("## 1. Structured Session Summary\nOnly summary.", encoding="utf-8")
    with pytest.raises(DnDScribeError, match="Missing diarized transcript") as exc_info:
        await pipeline.regenerate_summary(
            bad_notes,
            model="gemini-4-neon",
            party_members=sample_members,
        )
    assert "Cleaned Diarized Transcript" in exc_info.value.user_message


async def test_pipeline_paid_tier_pipelines_next_chunk_upload_and_keeps_continuity(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Paid Tier should prefetch Chunk 2 upload/polling during Chunk 1 generation."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    async def fake_split(
        mp3_path: Path,
        output_dir: Path,
        **_kwargs: object,
    ) -> list[AudioChunk]:
        output_dir.mkdir(parents=True, exist_ok=True)
        p1 = output_dir / "part_01.mp3"
        p2 = output_dir / "part_02.mp3"
        p1.write_bytes(b"P1")
        p2.write_bytes(b"P2")
        return [
            AudioChunk(
                index=1,
                total_chunks=2,
                path=p1,
                start_seconds=0.0,
                content_start_seconds=0.0,
                end_seconds=3600.0,
            ),
            AudioChunk(
                index=2,
                total_chunks=2,
                path=p2,
                start_seconds=3540.0,
                content_start_seconds=3600.0,
                end_seconds=7200.0,
            ),
        ]

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    converter.split_mp3_into_chunks = AsyncMock(side_effect=fake_split)

    upload_order: list[str] = []
    deleted_names: list[str] = []
    chunk2_uploaded = False

    def fake_upload(*, file: str) -> SimpleNamespace:
        nonlocal chunk2_uploaded
        name = "files/chunk1" if file.endswith("part_01.mp3") else "files/chunk2"
        upload_order.append(f"upload:{name}")
        if name == "files/chunk2":
            chunk2_uploaded = True
        return SimpleNamespace(
            name=name,
            state=SimpleNamespace(name="ACTIVE"),
            mime_type="audio/mpeg",
        )

    def fake_get(*, name: str) -> SimpleNamespace:
        return SimpleNamespace(
            name=name,
            state=SimpleNamespace(name="ACTIVE"),
            mime_type="audio/mpeg",
        )

    def fake_delete(*, name: str) -> None:
        deleted_names.append(name)

    captured_prompts: list[str] = []

    def fake_generate(*, model: str, contents: object, **_kwargs: object) -> SimpleNamespace:
        del model
        prompt_text = str(contents[-1]) if isinstance(contents, list) else str(contents)
        captured_prompts.append(prompt_text)
        if len(captured_prompts) == 1:
            upload_order.append("generate:chunk1")
            return SimpleNamespace(text="**[Denis / Resner]:** Follow the lantern!")
        if len(captured_prompts) == 2:
            upload_order.append("generate:chunk2")
            return SimpleNamespace(text="**[Zac / Speranza]:** Found the vault door.")
        return SimpleNamespace(text="## 1. Structured Session Summary\n- Pipelined session.")

    mock_genai_client.files.upload.side_effect = fake_upload
    mock_genai_client.files.get.side_effect = fake_get
    mock_genai_client.files.delete.side_effect = fake_delete
    mock_genai_client.models.generate_content.side_effect = fake_generate

    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=tmp_path / "ckpts_pipe",
    )
    paid_cfg = ChunkingConfig(
        enabled=True,
        is_free_tier=False,
        chunk_duration_minutes=60,
        overlap_seconds=60,
        request_delay_seconds=65,
    )

    events: list[ProgressEvent] = []
    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        party_members=sample_members,
        chunking=paid_cfg,
        on_progress=events.append,
    )

    assert summary.processed == 1
    assert chunk2_uploaded is True
    assert "Follow the lantern!" in captured_prompts[1]
    assert set(deleted_names) == {"files/chunk1", "files/chunk2"}
    assert any("pre-uploaded Paid Tier audio for Part 2/2" in e.message for e in events)


async def test_pipeline_paid_tier_cleans_up_prefetched_file_on_chunk1_error(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """If Chunk 1 fails after Chunk 2 was prefetched, both remote files must be deleted."""
    converter = MagicMock(spec=AudioConverter)

    async def fake_convert(input_path: Path, output_dir: Path) -> Path:
        out = output_dir / f"{input_path.stem}_converted.mp3"
        out.write_bytes(b"MP3")
        return out

    async def fake_split(
        mp3_path: Path,
        output_dir: Path,
        **_kwargs: object,
    ) -> list[AudioChunk]:
        output_dir.mkdir(parents=True, exist_ok=True)
        p1 = output_dir / "part_01.mp3"
        p2 = output_dir / "part_02.mp3"
        p1.write_bytes(b"P1")
        p2.write_bytes(b"P2")
        return [
            AudioChunk(
                index=1,
                total_chunks=2,
                path=p1,
                start_seconds=0.0,
                content_start_seconds=0.0,
                end_seconds=3600.0,
            ),
            AudioChunk(
                index=2,
                total_chunks=2,
                path=p2,
                start_seconds=3540.0,
                content_start_seconds=3600.0,
                end_seconds=7200.0,
            ),
        ]

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    converter.split_mp3_into_chunks = AsyncMock(side_effect=fake_split)

    import threading

    chunk2_ready = threading.Event()
    deleted_names: list[str] = []

    def fake_upload(*, file: str) -> SimpleNamespace:
        name = "files/chunk1" if file.endswith("part_01.mp3") else "files/chunk2"
        return SimpleNamespace(
            name=name,
            state=SimpleNamespace(name="ACTIVE"),
            mime_type="audio/mpeg",
        )

    def fake_get(*, name: str) -> SimpleNamespace:
        if name == "files/chunk2":
            chunk2_ready.set()
        return SimpleNamespace(
            name=name,
            state=SimpleNamespace(name="ACTIVE"),
            mime_type="audio/mpeg",
        )

    def fake_delete(*, name: str) -> None:
        deleted_names.append(name)

    def fake_generate(*, model: str, contents: object, **_kwargs: object) -> SimpleNamespace:
        del model, contents
        chunk2_ready.wait(timeout=2.0)
        raise RuntimeError("Chunk 1 generation exploded")

    mock_genai_client.files.upload.side_effect = fake_upload
    mock_genai_client.files.get.side_effect = fake_get
    mock_genai_client.files.delete.side_effect = fake_delete
    mock_genai_client.models.generate_content.side_effect = fake_generate

    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        checkpoint_dir=tmp_path / "ckpts_pipe_err",
    )
    paid_cfg = ChunkingConfig(
        enabled=True,
        is_free_tier=False,
        chunk_duration_minutes=60,
        overlap_seconds=60,
        request_delay_seconds=65,
    )

    summary = await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        party_members=sample_members,
        chunking=paid_cfg,
    )

    assert summary.failed == 1
    assert chunk2_ready.is_set()
    assert set(deleted_names) == {"files/chunk1", "files/chunk2"}


def test_inspect_and_discard_checkpoint_roundtrip_and_corruption(
    tmp_path: Path,
    sample_audio_file: Path,
) -> None:
    """Checkpoint helpers should summarize valid state, tolerate corruption, and discard."""
    ckpt_dir = tmp_path / "ckpts"
    ckpt_dir.mkdir()
    chunking = ChunkingConfig(enabled=True, chunk_duration_minutes=60, overlap_seconds=60)
    model = "gemini-4-hydrogen"

    # Missing checkpoint -> None / False
    assert (
        inspect_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is None
    )
    assert (
        discard_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is False
    )

    fingerprint = _compute_session_fingerprint(
        sample_audio_file,
        model,
        chunking,
        "en",
        trim_silence=False,
    )
    ckpt_path = ckpt_dir / f"{fingerprint}.json"

    # Corrupted JSON -> None
    ckpt_path.write_text("{not valid json", encoding="utf-8")
    assert (
        inspect_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is None
    )

    # Empty entries -> None
    empty_ckpt = SessionCheckpoint(
        fingerprint=fingerprint,
        source_name=sample_audio_file.name,
        total_chunks=3,
        entries={},
    )
    ckpt_path.write_text(empty_ckpt.model_dump_json(), encoding="utf-8")
    assert (
        inspect_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is None
    )

    # Mismatched fingerprint -> None
    wrong_fp = SessionCheckpoint(
        fingerprint="deadbeef",
        source_name=sample_audio_file.name,
        total_chunks=3,
        entries={
            1: ChunkCheckpointEntry(
                index=1,
                start_label="00:00:00",
                end_label="01:00:00",
                transcript="Hello",
            )
        },
    )
    ckpt_path.write_text(wrong_fp.model_dump_json(), encoding="utf-8")
    assert (
        inspect_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is None
    )

    # Valid partial checkpoint with unsorted keys -> sorted completed_indices
    valid_ckpt = SessionCheckpoint(
        fingerprint=fingerprint,
        source_name=sample_audio_file.name,
        total_chunks=4,
        entries={
            3: ChunkCheckpointEntry(
                index=3,
                start_label="02:00:00",
                end_label="03:00:00",
                transcript="Part 3",
            ),
            1: ChunkCheckpointEntry(
                index=1,
                start_label="00:00:00",
                end_label="01:00:00",
                transcript="Part 1",
            ),
        },
    )
    ckpt_path.write_text(valid_ckpt.model_dump_json(), encoding="utf-8")
    status = inspect_checkpoint(
        sample_audio_file,
        model=model,
        chunking=chunking,
        output_language="en",
        checkpoint_dir=ckpt_dir,
    )
    assert status is not None
    assert status.fingerprint == fingerprint
    assert status.source_name == sample_audio_file.name
    assert status.completed_chunks == 2
    assert status.total_chunks == 4
    assert status.completed_indices == [1, 3]

    # Discard deletes file once, then returns False
    assert (
        discard_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is True
    )
    assert not ckpt_path.exists()
    assert (
        discard_checkpoint(
            sample_audio_file,
            model=model,
            chunking=chunking,
            output_language="en",
            checkpoint_dir=ckpt_dir,
        )
        is False
    )


async def test_pipeline_reuses_cached_converted_mp3_and_invalidates_on_trim_change(
    tmp_path: Path,
    sample_audio_file: Path,
    sample_members: list[PartyMember],
    mock_genai_client: MagicMock,
) -> None:
    """Pipeline should reuse cached mono MP3s, invalidate on trim change, and prune old files."""
    cache_dir = tmp_path / "audio_cache"
    converter = MagicMock(spec=AudioConverter)
    converter.get_audio_duration = AsyncMock(return_value=120.0)

    async def fake_convert(
        input_path: Path,
        output_dir: Path,
        *,
        trim_silence: bool = False,
    ) -> Path:
        out = output_dir / f"{input_path.stem}_{int(trim_silence)}.mp3"
        out.write_bytes(b"MP3DATA")
        return out

    converter.convert_to_mono_mp3 = AsyncMock(side_effect=fake_convert)
    gemini = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    pipeline = TranscriptionPipeline(
        gemini_client=gemini,
        audio_converter=converter,
        audio_cache_dir=cache_dir,
    )

    events_first: list[ProgressEvent] = []
    await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        summary_prompt_template="{party_info}",
        party_members=sample_members,
        trim_silence=True,
        on_progress=events_first.append,
    )
    assert converter.convert_to_mono_mp3.await_count == 1
    assert len(list(cache_dir.glob("*.mp3"))) == 1

    # Second run with identical audio & trim_silence=True reuses cached MP3
    events_second: list[ProgressEvent] = []
    await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        summary_prompt_template="{party_info}",
        party_members=sample_members,
        trim_silence=True,
        on_progress=events_second.append,
    )
    assert converter.convert_to_mono_mp3.await_count == 1
    assert any("Reusing cached silence-trimmed mono MP3" in e.message for e in events_second)

    # Flipping trim_silence invalidates cache key and triggers fresh conversion
    await pipeline.run(
        sample_audio_file,
        model="gemini-4-hydrogen",
        chunk_prompt_template="{party_info}",
        summary_prompt_template="{party_info}",
        party_members=sample_members,
        trim_silence=False,
    )
    assert converter.convert_to_mono_mp3.await_count == 2
    assert len(list(cache_dir.glob("*.mp3"))) == 2

    # Pruning keeps at most MAX_CACHED_AUDIO_FILES newest entries
    prune_dir = tmp_path / "prune_cache"
    prune_dir.mkdir()
    for idx in range(MAX_CACHED_AUDIO_FILES + 3):
        entry = prune_dir / f"cached_{idx:02d}.mp3"
        entry.write_bytes(b"MP3")
        mtime = 1_700_000_000 + idx
        import os

        os.utime(entry, (mtime, mtime))

    _prune_audio_cache(prune_dir)
    remaining = sorted(p.name for p in prune_dir.glob("*.mp3"))
    assert len(remaining) == MAX_CACHED_AUDIO_FILES
    assert "cached_00.mp3" not in remaining
    assert f"cached_{MAX_CACHED_AUDIO_FILES + 2:02d}.mp3" in remaining
