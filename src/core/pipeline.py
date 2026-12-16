"""Async single-file, chunked, and batch session transcription pipeline."""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import logging
import math
import os
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from enum import Enum
from pathlib import Path
from typing import TypeVar

import platformdirs
from pydantic import BaseModel, Field, ValidationError

from src.core.audio_converter import (
    SUPPORTED_AUDIO_EXTENSIONS,
    AudioChunk,
    AudioConverter,
    format_timestamp,
    is_supported_audio_file,
)
from src.core.config_manager import APP_NAME, ChunkingConfig, PartyMember
from src.core.exceptions import (
    AudioConversionError,
    AuthenticationError,
    DnDScribeError,
    GeminiServiceError,
    PipelineCancelledError,
    RateLimitError,
)
from src.core.gemini_client import GeminiClient
from src.core.prompts import (
    extract_transcript_tail,
    render_chunk_prompt,
    render_synthesis_prompt,
    render_system_prompt,
    split_summary_and_transcript,
)

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
DEFAULT_TRANSIENT_RETRY_DELAYS: tuple[float, ...] = (10.0, 25.0, 45.0)


class PipelineStage(str, Enum):
    """Lifecycle stages reported during pipeline execution."""

    DISCOVERING = "discovering"
    SKIPPED = "skipped"
    CONVERTING = "converting"
    SPLITTING = "splitting"
    UPLOADING = "uploading"
    POLLING = "polling"
    GENERATING = "generating"
    WAITING = "waiting"
    SYNTHESIZING = "synthesizing"
    SAVING = "saving"
    CLEANING_UP = "cleaning_up"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ProgressEvent(BaseModel):
    """Typed progress update emitted to UI listeners."""

    stage: PipelineStage
    message: str
    file_path: Path | None = None
    file_index: int = 0
    total_files: int = 0
    progress: float = 0.0
    is_error: bool = False


class FileResult(BaseModel):
    """Result record for a single audio recording processed by the pipeline."""

    source_path: Path
    output_path: Path | None = None
    skipped: bool = False
    error: str | None = None


class BatchSummary(BaseModel):
    """Aggregated outcome of a single-file or batch folder pipeline run."""

    processed: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    results: list[FileResult] = Field(default_factory=list)


class ChunkCheckpointEntry(BaseModel):
    """Persisted intermediate output for a completed audio chunk."""

    index: int
    start_label: str
    end_label: str
    summary: str
    transcript: str
    raw_markdown: str


class SessionCheckpoint(BaseModel):
    """Checkpoint state enabling safe resume after rate limits or interruptions."""

    fingerprint: str
    source_name: str
    total_chunks: int
    entries: dict[int, ChunkCheckpointEntry] = Field(default_factory=dict)


ProgressCallback = Callable[[ProgressEvent], None | Awaitable[None]]


def get_output_markdown_path(audio_path: Path) -> Path:
    """Return the expected ``*_notes.md`` output path alongside ``audio_path``.

    Args:
        audio_path: Source audio file path.

    Returns:
        Markdown output file path in the same parent directory.
    """
    return audio_path.with_name(f"{audio_path.stem}_notes.md")


def discover_audio_files(target_path: Path) -> list[Path]:
    """Discover supported audio files from a single file or a folder.

    Args:
        target_path: Path to an audio file or a directory containing recordings.

    Returns:
        Sorted list of supported audio file paths.

    Raises:
        AudioConversionError: If the path does not exist or a single file has an
            unsupported extension.
    """
    if not target_path.exists():
        raise AudioConversionError(
            f"Input path does not exist: '{target_path}'",
            user_message=f"Selected input path does not exist: {target_path}",
        )

    if target_path.is_file():
        if not is_supported_audio_file(target_path):
            supported = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
            raise AudioConversionError(
                f"Unsupported audio format: '{target_path.suffix}'",
                user_message=(
                    f"Unsupported audio format '{target_path.suffix}'. "
                    f"Supported formats: {supported}."
                ),
            )
        return [target_path]

    if target_path.is_dir():
        files = [
            entry
            for entry in target_path.iterdir()
            if entry.is_file() and is_supported_audio_file(entry)
        ]
        files.sort(key=lambda path: path.name.casefold())
        return files

    raise AudioConversionError(
        f"Invalid input path: '{target_path}'",
        user_message="Please select a valid audio file or directory.",
    )


def _is_daily_quota_error(exc: RateLimitError) -> bool:
    upper = str(exc).upper()
    return any(marker in upper for marker in ("PER DAY", "PER_DAY", "RPD", "DAILY"))


def _compute_session_fingerprint(
    audio_path: Path,
    model: str,
    chunking: ChunkingConfig,
    output_language: str,
) -> str:
    stat = audio_path.stat()
    raw = "|".join(
        [
            str(audio_path.resolve()),
            str(stat.st_size),
            str(stat.st_mtime_ns),
            model.strip(),
            str(chunking.chunk_duration_minutes),
            str(chunking.overlap_seconds),
            output_language.strip().lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _assemble_chunked_markdown(
    unified_summary: str,
    entries: Sequence[ChunkCheckpointEntry],
) -> str:
    summary_text = unified_summary.strip()
    transcript_blocks: list[str] = []
    for entry in entries:
        body = entry.transcript.strip() or entry.raw_markdown.strip()
        if body:
            transcript_blocks.append(
                f"### Part {entry.index} ({entry.start_label} - {entry.end_label})\n\n{body}"
            )

    transcript_section = "\n\n".join(transcript_blocks)
    if summary_text and transcript_section:
        return (
            f"{summary_text}\n\n"
            "## 2. Cleaned Diarized Transcript\n\n"
            f"{transcript_section}\n"
        )
    if summary_text:
        return f"{summary_text}\n"
    return f"{transcript_section}\n"


class TranscriptionPipeline:
    """Orchestrates conversion, optional chunking, Gemini generation, and cleanup."""

    def __init__(
        self,
        gemini_client: GeminiClient,
        audio_converter: AudioConverter | None = None,
        checkpoint_dir: Path | None = None,
        transient_retry_delays: Sequence[float] | None = None,
    ) -> None:
        """Initialize the transcription pipeline.

        Args:
            gemini_client: Configured Gemini API client wrapper.
            audio_converter: Optional converter instance (defaults to ``AudioConverter()``).
            checkpoint_dir: Optional directory for resumable chunk checkpoints.
            transient_retry_delays: Backoff delays (seconds) for transient 5xx/503 retries.
        """
        self._gemini_client = gemini_client
        self._audio_converter = audio_converter or AudioConverter()
        self._checkpoint_dir = checkpoint_dir or (
            Path(platformdirs.user_cache_dir(APP_NAME, appauthor=False)) / "checkpoints"
        )
        self._transient_retry_delays: tuple[float, ...] = (
            tuple(transient_retry_delays)
            if transient_retry_delays is not None
            else DEFAULT_TRANSIENT_RETRY_DELAYS
        )

    async def _emit(
        self,
        callback: ProgressCallback | None,
        event: ProgressEvent,
    ) -> None:
        if callback is None:
            return
        outcome = callback(event)
        if inspect.isawaitable(outcome):
            await outcome

    @staticmethod
    def _ensure_not_cancelled(cancel_event: asyncio.Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise PipelineCancelledError("Session processing cancelled by user.")

    def _checkpoint_path(self, fingerprint: str) -> Path:
        return self._checkpoint_dir / f"{fingerprint}.json"

    def _load_checkpoint(
        self,
        fingerprint: str,
        source_name: str,
        total_chunks: int,
    ) -> SessionCheckpoint:
        path = self._checkpoint_path(fingerprint)
        if path.is_file():
            try:
                loaded = SessionCheckpoint.model_validate_json(
                    path.read_text(encoding="utf-8")
                )
                if loaded.fingerprint == fingerprint and loaded.total_chunks == total_chunks:
                    return loaded
            except (OSError, ValidationError, ValueError) as exc:
                logger.warning("Ignoring unreadable checkpoint '%s': %s", path, exc)

        return SessionCheckpoint(
            fingerprint=fingerprint,
            source_name=source_name,
            total_chunks=total_chunks,
        )

    def _save_checkpoint(self, checkpoint: SessionCheckpoint) -> None:
        self._checkpoint_dir.mkdir(parents=True, exist_ok=True)
        target = self._checkpoint_path(checkpoint.fingerprint)
        payload = checkpoint.model_dump_json(indent=2)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._checkpoint_dir,
                prefix=".ckpt_",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(payload)
            os.replace(tmp_path, target)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def _delete_checkpoint(self, fingerprint: str) -> None:
        self._checkpoint_path(fingerprint).unlink(missing_ok=True)

    async def _wait_with_countdown(
        self,
        seconds: float,
        *,
        reason: str,
        audio_path: Path,
        file_index: int,
        total_files: int,
        progress: float,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> None:
        remaining = float(seconds)
        if remaining <= 0:
            return

        last_reported = -1.0
        while remaining > 0:
            self._ensure_not_cancelled(cancel_event)
            if last_reported < 0 or (last_reported - remaining) >= 15.0:
                last_reported = remaining
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.WAITING,
                        message=f"{reason} ({math.ceil(remaining)}s remaining)...",
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=progress,
                    ),
                )

            step = min(1.0, remaining)
            if cancel_event is None:
                await asyncio.sleep(step)
            else:
                try:
                    await asyncio.wait_for(cancel_event.wait(), timeout=step)
                    raise PipelineCancelledError("Session processing cancelled by user.")
                except asyncio.TimeoutError:
                    pass
            remaining -= step

    async def _call_with_retry(
        self,
        operation: Callable[[], Awaitable[_T]],
        *,
        max_retries: int,
        cooldown_seconds: int,
        audio_path: Path,
        file_index: int,
        total_files: int,
        progress: float,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> _T:
        rate_limit_attempt = 0
        transient_attempt = 0
        total_transient = len(self._transient_retry_delays)

        while True:
            try:
                return await operation()
            except RateLimitError as exc:
                if _is_daily_quota_error(exc) or rate_limit_attempt >= max_retries:
                    raise
                rate_limit_attempt += 1
                wait_secs = max(exc.retry_after_seconds or 0.0, float(cooldown_seconds), 1.0)
                await self._wait_with_countdown(
                    wait_secs,
                    reason=(
                        f"Rate limit reached; retrying "
                        f"(attempt {rate_limit_attempt}/{max_retries})"
                    ),
                    audio_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=progress,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
            except GeminiServiceError as exc:
                if not exc.is_transient or transient_attempt >= total_transient:
                    raise
                wait_secs = max(0.0, float(self._transient_retry_delays[transient_attempt]))
                transient_attempt += 1
                status_label = f"HTTP {exc.status_code}" if exc.status_code else "5xx"
                await self._wait_with_countdown(
                    wait_secs,
                    reason=(
                        f"Gemini server temporarily unavailable ({status_label}); "
                        f"retrying (attempt {transient_attempt}/{total_transient})"
                    ),
                    audio_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=progress,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )

    async def _transcribe_audio_segment(
        self,
        segment_path: Path,
        *,
        source_path: Path,
        model: str,
        prompt: str,
        label: str,
        file_index: int,
        total_files: int,
        progress_base: float,
        progress_span: float,
        max_rate_limit_retries: int,
        cooldown_seconds: int,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> str:
        remote_file_name: str | None = None
        try:
            self._ensure_not_cancelled(cancel_event)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.UPLOADING,
                    message=f"Uploading {label} to Gemini Files API...",
                    file_path=source_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=progress_base + progress_span * 0.25,
                ),
            )
            uploaded_file = await self._call_with_retry(
                lambda: self._gemini_client.upload_audio(segment_path),
                max_retries=max_rate_limit_retries,
                cooldown_seconds=cooldown_seconds,
                audio_path=source_path,
                file_index=file_index,
                total_files=total_files,
                progress=progress_base + progress_span * 0.25,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
            remote_file_name = uploaded_file.name

            self._ensure_not_cancelled(cancel_event)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.POLLING,
                    message=f"Waiting for Gemini to process {label}...",
                    file_path=source_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=progress_base + progress_span * 0.50,
                ),
            )
            active_file = await self._gemini_client.wait_until_active(
                remote_file_name,
                cancel_event=cancel_event,
            )

            self._ensure_not_cancelled(cancel_event)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.GENERATING,
                    message=f"Generating summary and diarized transcript for {label}...",
                    file_path=source_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=progress_base + progress_span * 0.80,
                ),
            )
            return await self._call_with_retry(
                lambda: self._gemini_client.generate_session_notes(
                    model=model,
                    uploaded_file=active_file,
                    prompt=prompt,
                ),
                max_retries=max_rate_limit_retries,
                cooldown_seconds=cooldown_seconds,
                audio_path=source_path,
                file_index=file_index,
                total_files=total_files,
                progress=progress_base + progress_span * 0.80,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
        finally:
            if remote_file_name:
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.CLEANING_UP,
                        message=f"Cleaning up remote file for {label}...",
                        file_path=source_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=progress_base + progress_span,
                    ),
                )
                await asyncio.shield(self._gemini_client.delete_file(remote_file_name))

    async def _process_chunked_mp3(
        self,
        *,
        audio_path: Path,
        converted_mp3: Path,
        tmp_dir: Path,
        chunks: Sequence[AudioChunk],
        model: str,
        prompt_template: str,
        party_members: Sequence[PartyMember],
        output_language: str,
        chunking: ChunkingConfig,
        file_index: int,
        total_files: int,
        base_progress: float,
        slice_span: float,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> str:
        del tmp_dir  # Managed by outer TemporaryDirectory context
        fingerprint = await asyncio.to_thread(
            _compute_session_fingerprint,
            audio_path,
            model,
            chunking,
            output_language,
        )
        checkpoint = await asyncio.to_thread(
            self._load_checkpoint,
            fingerprint,
            audio_path.name,
            len(chunks),
        )

        rolling_summaries: list[str] = []
        previous_tail = ""
        made_api_call_in_run = False
        work_span = slice_span * 0.65
        per_chunk_span = work_span / (len(chunks) + 1)

        for chunk in chunks:
            self._ensure_not_cancelled(cancel_event)
            start_label = format_timestamp(chunk.content_start_seconds)
            end_label = format_timestamp(chunk.end_seconds)
            chunk_base = base_progress + slice_span * 0.25 + (chunk.index - 1) * per_chunk_span

            existing = checkpoint.entries.get(chunk.index)
            if existing is not None:
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.SKIPPED,
                        message=(
                            f"Resuming from checkpoint: skipping Part "
                            f"{chunk.index}/{chunk.total_chunks} ({start_label} - {end_label})."
                        ),
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=chunk_base + per_chunk_span,
                    ),
                )
                if existing.summary.strip():
                    rolling_summaries.append(existing.summary.strip())
                if existing.transcript.strip():
                    previous_tail = extract_transcript_tail(existing.transcript)
                continue

            if made_api_call_in_run and chunking.request_delay_seconds > 0:
                await self._wait_with_countdown(
                    chunking.request_delay_seconds,
                    reason=(
                        f"Cooling down before Part {chunk.index}/{chunk.total_chunks} "
                        "to respect TPM/RPM limits"
                    ),
                    audio_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=chunk_base,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )

            chunk_prompt = render_chunk_prompt(
                prompt_template,
                party_members,
                chunk_index=chunk.index,
                total_chunks=chunk.total_chunks,
                overlap_seconds=chunking.overlap_seconds,
                start_label=start_label,
                end_label=end_label,
                output_language=output_language,
                rolling_summary="\n\n".join(rolling_summaries),
                previous_transcript_tail=previous_tail,
            )

            raw_markdown = await self._transcribe_audio_segment(
                chunk.path,
                source_path=audio_path,
                model=model,
                prompt=chunk_prompt,
                label=(
                    f"'{audio_path.name}' Part {chunk.index}/{chunk.total_chunks} "
                    f"({start_label} - {end_label})"
                ),
                file_index=file_index,
                total_files=total_files,
                progress_base=chunk_base,
                progress_span=per_chunk_span,
                max_rate_limit_retries=chunking.max_rate_limit_retries,
                cooldown_seconds=chunking.request_delay_seconds,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
            made_api_call_in_run = True

            summary_part, transcript_part = split_summary_and_transcript(raw_markdown)
            entry = ChunkCheckpointEntry(
                index=chunk.index,
                start_label=start_label,
                end_label=end_label,
                summary=summary_part,
                transcript=transcript_part,
                raw_markdown=raw_markdown,
            )
            checkpoint.entries[chunk.index] = entry
            await asyncio.to_thread(self._save_checkpoint, checkpoint)

            if summary_part.strip():
                rolling_summaries.append(summary_part.strip())
            if transcript_part.strip():
                previous_tail = extract_transcript_tail(transcript_part)

        synth_progress = base_progress + slice_span * 0.85
        if made_api_call_in_run and chunking.request_delay_seconds > 0:
            await self._wait_with_countdown(
                chunking.request_delay_seconds,
                reason="Cooling down before final summary synthesis",
                audio_path=audio_path,
                file_index=file_index,
                total_files=total_files,
                progress=synth_progress,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )

        ordered_entries = [checkpoint.entries[i] for i in sorted(checkpoint.entries)]
        chunk_summaries = [e.summary for e in ordered_entries if e.summary.strip()]

        if len(chunk_summaries) > 1:
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.SYNTHESIZING,
                    message=(
                        f"Merging {len(chunk_summaries)} segment summaries "
                        f"for '{audio_path.name}'..."
                    ),
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=synth_progress,
                ),
            )
            synthesis_prompt = render_synthesis_prompt(
                party_members,
                chunk_summaries,
                output_language=output_language,
            )
            unified_summary = await self._call_with_retry(
                lambda: self._gemini_client.generate_text(
                    model=model,
                    prompt=synthesis_prompt,
                ),
                max_retries=chunking.max_rate_limit_retries,
                cooldown_seconds=chunking.request_delay_seconds,
                audio_path=audio_path,
                file_index=file_index,
                total_files=total_files,
                progress=synth_progress,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
        elif chunk_summaries:
            unified_summary = chunk_summaries[0]
        else:
            unified_summary = ""

        final_markdown = _assemble_chunked_markdown(unified_summary, ordered_entries)
        await asyncio.to_thread(self._delete_checkpoint, fingerprint)
        del converted_mp3
        return final_markdown

    async def process_file(
        self,
        audio_path: Path,
        *,
        model: str,
        prompt_template: str,
        party_members: Sequence[PartyMember],
        output_language: str = "auto",
        skip_if_exists: bool = False,
        chunking: ChunkingConfig | None = None,
        file_index: int = 1,
        total_files: int = 1,
        on_progress: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> FileResult:
        """Process a single audio file and write ``<stem>_notes.md`` beside it.

        Args:
            audio_path: Source audio file path.
            model: Gemini model identifier to invoke.
            prompt_template: System prompt template with optional ``{party_info}``.
            party_members: Active party roster for speaker diarization.
            skip_if_exists: When ``True``, skip if ``*_notes.md`` already exists.
            chunking: Optional long-audio splitting and rate-limit configuration.
            file_index: 1-based position within the batch.
            total_files: Total number of files in the batch.
            on_progress: Optional sync or async callback for progress events.
            cancel_event: Optional cancellation event.

        Returns:
            ``FileResult`` describing the outcome for ``audio_path``.
        """
        self._ensure_not_cancelled(cancel_event)
        output_path = get_output_markdown_path(audio_path)

        if skip_if_exists and output_path.exists():
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.SKIPPED,
                    message=f"Skipping '{audio_path.name}' ('{output_path.name}' already exists).",
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=file_index / max(total_files, 1),
                ),
            )
            return FileResult(source_path=audio_path, output_path=output_path, skipped=True)

        base_progress = (file_index - 1) / max(total_files, 1)
        slice_span = 1.0 / max(total_files, 1)

        with tempfile.TemporaryDirectory(prefix="dnd_scribe_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            self._ensure_not_cancelled(cancel_event)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.CONVERTING,
                    message=f"Converting '{audio_path.name}' to mono 64 kbps MP3...",
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=base_progress + slice_span * 0.12,
                ),
            )
            converted_mp3 = await self._audio_converter.convert_to_mono_mp3(
                audio_path,
                tmp_dir,
            )

            chunks: list[AudioChunk] = []
            if chunking is not None and chunking.enabled:
                self._ensure_not_cancelled(cancel_event)
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.SPLITTING,
                        message=(
                            f"Analyzing '{audio_path.name}' for "
                            f"{chunking.chunk_duration_minutes}-min silence-aligned chunks..."
                        ),
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.20,
                    ),
                )
                chunks_dir = tmp_dir / "chunks"
                chunks = await self._audio_converter.split_mp3_into_chunks(
                    converted_mp3,
                    chunks_dir,
                    chunk_duration_seconds=chunking.chunk_duration_minutes * 60.0,
                    overlap_seconds=float(chunking.overlap_seconds),
                    search_window_seconds=float(chunking.silence_search_window_seconds),
                )

            if len(chunks) > 1 and chunking is not None:
                markdown_notes = await self._process_chunked_mp3(
                    audio_path=audio_path,
                    converted_mp3=converted_mp3,
                    tmp_dir=tmp_dir,
                    chunks=chunks,
                    model=model,
                    prompt_template=prompt_template,
                    party_members=party_members,
                    output_language=output_language,
                    chunking=chunking,
                    file_index=file_index,
                    total_files=total_files,
                    base_progress=base_progress,
                    slice_span=slice_span,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
            else:
                rendered_prompt = render_system_prompt(
                    prompt_template,
                    party_members,
                    output_language=output_language,
                )
                markdown_notes = await self._transcribe_audio_segment(
                    converted_mp3,
                    source_path=audio_path,
                    model=model,
                    prompt=rendered_prompt,
                    label=f"'{audio_path.name}'",
                    file_index=file_index,
                    total_files=total_files,
                    progress_base=base_progress + slice_span * 0.20,
                    progress_span=slice_span * 0.70,
                    max_rate_limit_retries=(
                        chunking.max_rate_limit_retries if chunking else 0
                    ),
                    cooldown_seconds=chunking.request_delay_seconds if chunking else 65,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )

            self._ensure_not_cancelled(cancel_event)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.SAVING,
                    message=f"Saving notes to '{output_path.name}'...",
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=base_progress + slice_span * 0.95,
                ),
            )
            await asyncio.to_thread(
                output_path.write_text,
                markdown_notes.rstrip() + "\n",
                "utf-8",
            )

            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.COMPLETED,
                    message=f"Finished '{audio_path.name}' -> '{output_path.name}'.",
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=file_index / max(total_files, 1),
                ),
            )
            return FileResult(source_path=audio_path, output_path=output_path)

    async def run(
        self,
        target_path: Path,
        *,
        model: str,
        prompt_template: str,
        party_members: Sequence[PartyMember],
        output_language: str = "auto",
        skip_existing_in_batch: bool = True,
        chunking: ChunkingConfig | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> BatchSummary:
        """Process a single file or batch folder of session recordings.

        Args:
            target_path: Single audio file path or directory path.
            model: Gemini model identifier to invoke.
            prompt_template: System prompt template with optional ``{party_info}``.
            party_members: Active party roster for speaker diarization.
            skip_existing_in_batch: Whether directory mode skips files with existing notes.
            chunking: Optional long-audio chunking & rate-limit pacing config.
            on_progress: Optional sync or async callback receiving ``ProgressEvent``.
            cancel_event: Optional event allowing graceful cancellation.

        Returns:
            ``BatchSummary`` containing counts and per-file outcomes.
        """
        await self._emit(
            on_progress,
            ProgressEvent(
                stage=PipelineStage.DISCOVERING,
                message=f"Scanning '{target_path}' for supported audio files...",
            ),
        )

        is_batch = target_path.is_dir()
        audio_files = discover_audio_files(target_path)
        if not audio_files:
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.COMPLETED,
                    message="No supported audio files found in the selected folder.",
                    progress=1.0,
                ),
            )
            return BatchSummary()

        summary = BatchSummary()
        total_files = len(audio_files)

        for idx, audio_path in enumerate(audio_files, start=1):
            try:
                result = await self.process_file(
                    audio_path,
                    model=model,
                    prompt_template=prompt_template,
                    party_members=party_members,
                    output_language=output_language,
                    skip_if_exists=is_batch and skip_existing_in_batch,
                    chunking=chunking,
                    file_index=idx,
                    total_files=total_files,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
                summary.results.append(result)
                if result.skipped:
                    summary.skipped += 1
                else:
                    summary.processed += 1
            except PipelineCancelledError:
                summary.cancelled = True
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.CANCELLED,
                        message="Processing cancelled by user.",
                        file_path=audio_path,
                        file_index=idx,
                        total_files=total_files,
                    ),
                )
                break
            except (AuthenticationError, RateLimitError) as exc:
                summary.failed += 1
                summary.results.append(
                    FileResult(source_path=audio_path, error=exc.user_message)
                )
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.FAILED,
                        message=exc.user_message,
                        file_path=audio_path,
                        file_index=idx,
                        total_files=total_files,
                        is_error=True,
                    ),
                )
                raise
            except DnDScribeError as exc:
                summary.failed += 1
                summary.results.append(
                    FileResult(source_path=audio_path, error=exc.user_message)
                )
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.FAILED,
                        message=f"Error processing '{audio_path.name}': {exc.user_message}",
                        file_path=audio_path,
                        file_index=idx,
                        total_files=total_files,
                        is_error=True,
                    ),
                )
            except Exception as exc:
                summary.failed += 1
                err_msg = f"Unexpected error processing '{audio_path.name}': {exc}"
                summary.results.append(FileResult(source_path=audio_path, error=err_msg))
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.FAILED,
                        message=err_msg,
                        file_path=audio_path,
                        file_index=idx,
                        total_files=total_files,
                        is_error=True,
                    ),
                )

        return summary
