"""Async single-file, chunked, and batch session transcription pipeline."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import inspect
import logging
import math
import os
import shutil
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
from src.core.gemini_client import (
    GeminiClient,
    GenerationResult,
    TokenUsage,
    UploadedFileInfo,
)
from src.core.prompts import (
    DEFAULT_CHUNK_PROMPT,
    DEFAULT_SUMMARY_PROMPT,
    clean_chunk_transcript,
    clean_summary_markdown,
    extract_transcript_from_notes,
    extract_transcript_tail,
    render_chunk_prompt,
    render_summary_prompt,
    strip_chunk_artifacts,
)

logger = logging.getLogger(__name__)
_T = TypeVar("_T")
DEFAULT_TRANSIENT_RETRY_DELAYS: tuple[float, ...] = (10.0, 25.0, 45.0)
MAX_CACHED_AUDIO_FILES: int = 10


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
    usage: TokenUsage | None = None


class FileResult(BaseModel):
    """Result record for a single audio recording processed by the pipeline."""

    source_path: Path
    output_path: Path | None = None
    skipped: bool = False
    error: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)


class BatchSummary(BaseModel):
    """Aggregated outcome of a single-file or batch folder pipeline run."""

    processed: int = 0
    skipped: int = 0
    failed: int = 0
    cancelled: bool = False
    results: list[FileResult] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)


class ChunkCheckpointEntry(BaseModel):
    """Persisted Phase 1 transcript output for a completed audio chunk."""

    index: int
    start_label: str
    end_label: str
    transcript: str
    usage: TokenUsage = Field(default_factory=TokenUsage)


class SessionCheckpoint(BaseModel):
    """Checkpoint state enabling safe resume after rate limits or interruptions."""

    fingerprint: str
    source_name: str
    total_chunks: int
    entries: dict[int, ChunkCheckpointEntry] = Field(default_factory=dict)


class CheckpointStatus(BaseModel):
    """Lightweight summary of a saved chunk checkpoint for UI display."""

    fingerprint: str
    source_name: str
    completed_chunks: int
    total_chunks: int
    completed_indices: list[int] = Field(default_factory=list)


def default_checkpoint_dir() -> Path:
    """Return the default cache directory used for resumable chunk checkpoints."""
    return Path(platformdirs.user_cache_dir(APP_NAME, appauthor=False)) / "checkpoints"


def default_audio_cache_dir() -> Path:
    """Return the default cache directory storing converted mono 64 kbps MP3 files."""
    return Path(platformdirs.user_cache_dir(APP_NAME, appauthor=False)) / "audio_cache"


def _compute_audio_cache_key(audio_path: Path, *, trim_silence: bool) -> str:
    stat = audio_path.stat()
    raw = "|".join(
        [
            str(audio_path.resolve()),
            str(stat.st_size),
            str(stat.st_mtime_ns),
            "mono_64k_mp3",
            str(trim_silence),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _prune_audio_cache(cache_dir: Path, max_files: int = MAX_CACHED_AUDIO_FILES) -> None:
    """Keep at most ``max_files`` newest cached MP3 files in ``cache_dir``."""
    try:
        entries = [
            entry for entry in cache_dir.glob("*.mp3") if entry.is_file()
        ]
    except OSError:
        return
    if len(entries) <= max_files:
        return
    entries_with_mtime: list[tuple[int, Path]] = []
    for entry in entries:
        try:
            entries_with_mtime.append((entry.stat().st_mtime_ns, entry))
        except OSError:
            continue
    entries_with_mtime.sort(key=lambda item: item[0])
    to_remove = len(entries_with_mtime) - max_files
    for _, stale_path in entries_with_mtime[:to_remove]:
        with contextlib.suppress(OSError):
            stale_path.unlink(missing_ok=True)


def _store_cached_audio(src_mp3: Path, cache_path: Path) -> None:
    """Atomically store a converted MP3 in the local audio cache and prune old entries."""
    tmp_path: Path | None = None
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=cache_path.parent,
            prefix=f".{cache_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
        shutil.copy2(src_mp3, tmp_path)
        os.replace(tmp_path, cache_path)
        tmp_path = None
        _prune_audio_cache(cache_path.parent)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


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
    *,
    trim_silence: bool = False,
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
            str(trim_silence),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def inspect_checkpoint(
    audio_path: Path,
    *,
    model: str,
    chunking: ChunkingConfig,
    output_language: str,
    trim_silence: bool = False,
    checkpoint_dir: Path | None = None,
) -> CheckpointStatus | None:
    """Inspect whether a valid partial chunk checkpoint exists for ``audio_path``.

    Args:
        audio_path: Source audio file path.
        model: Phase 1 Gemini model identifier.
        chunking: Active chunking configuration.
        output_language: Active output language setting.
        trim_silence: Whether silence trimming is enabled.
        checkpoint_dir: Optional override directory for checkpoint JSON files.

    Returns:
        ``CheckpointStatus`` when a valid non-empty checkpoint matches, else ``None``.
    """
    if not audio_path.is_file() or not model.strip():
        return None
    try:
        fingerprint = _compute_session_fingerprint(
            audio_path,
            model,
            chunking,
            output_language,
            trim_silence=trim_silence,
        )
    except OSError:
        return None

    target_dir = checkpoint_dir or default_checkpoint_dir()
    ckpt_path = target_dir / f"{fingerprint}.json"
    if not ckpt_path.is_file():
        return None

    try:
        loaded = SessionCheckpoint.model_validate_json(ckpt_path.read_text(encoding="utf-8"))
    except (OSError, ValidationError, ValueError) as exc:
        logger.warning("Ignoring unreadable checkpoint '%s': %s", ckpt_path, exc)
        return None

    if loaded.fingerprint != fingerprint or not loaded.entries:
        return None

    indices = sorted(loaded.entries)
    return CheckpointStatus(
        fingerprint=loaded.fingerprint,
        source_name=loaded.source_name,
        completed_chunks=len(indices),
        total_chunks=loaded.total_chunks,
        completed_indices=indices,
    )


def discard_checkpoint(
    audio_path: Path,
    *,
    model: str,
    chunking: ChunkingConfig,
    output_language: str,
    trim_silence: bool = False,
    checkpoint_dir: Path | None = None,
) -> bool:
    """Delete a saved chunk checkpoint matching ``audio_path`` and current settings.

    Args:
        audio_path: Source audio file path.
        model: Phase 1 Gemini model identifier.
        chunking: Active chunking configuration.
        output_language: Active output language setting.
        trim_silence: Whether silence trimming is enabled.
        checkpoint_dir: Optional override directory for checkpoint JSON files.

    Returns:
        ``True`` if an existing checkpoint file was deleted, else ``False``.
    """
    if not audio_path.is_file() or not model.strip():
        return False
    try:
        fingerprint = _compute_session_fingerprint(
            audio_path,
            model,
            chunking,
            output_language,
            trim_silence=trim_silence,
        )
    except OSError:
        return False

    target_dir = checkpoint_dir or default_checkpoint_dir()
    ckpt_path = target_dir / f"{fingerprint}.json"
    if not ckpt_path.is_file():
        return False
    try:
        ckpt_path.unlink()
    except OSError as exc:
        logger.warning("Failed to delete checkpoint '%s': %s", ckpt_path, exc)
        return False
    return True


def _write_text_atomically(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via a same-directory temp file and ``os.replace``."""
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _assemble_session_markdown(
    summary_markdown: str,
    transcript_blocks: Sequence[str],
) -> str:
    """Assemble the final Markdown document with one summary and one continuous transcript."""
    summary_text = summary_markdown.strip()
    cleaned_blocks = [
        cleaned
        for block in transcript_blocks
        if (cleaned := strip_chunk_artifacts(block))
    ]
    transcript_section = "\n\n".join(cleaned_blocks)

    if summary_text and transcript_section:
        return (
            f"{summary_text}\n\n"
            "## 2. Cleaned Diarized Transcript\n\n"
            f"{transcript_section}\n"
        )
    if summary_text:
        return f"{summary_text}\n"
    if transcript_section:
        return f"## 2. Cleaned Diarized Transcript\n\n{transcript_section}\n"
    return ""


class TranscriptionPipeline:
    """Orchestrates conversion, optional chunking, Gemini generation, and cleanup."""

    def __init__(
        self,
        gemini_client: GeminiClient,
        audio_converter: AudioConverter | None = None,
        checkpoint_dir: Path | None = None,
        audio_cache_dir: Path | None = None,
        transient_retry_delays: Sequence[float] | None = None,
    ) -> None:
        """Initialize the transcription pipeline.

        Args:
            gemini_client: Configured Gemini API client wrapper.
            audio_converter: Optional converter instance (defaults to ``AudioConverter()``).
            checkpoint_dir: Optional directory for resumable chunk checkpoints.
            audio_cache_dir: Optional directory for caching converted mono MP3 files.
            transient_retry_delays: Backoff delays (seconds) for transient 5xx/503 retries.
        """
        self._gemini_client = gemini_client
        self._audio_converter = audio_converter or AudioConverter()
        self._checkpoint_dir = checkpoint_dir or default_checkpoint_dir()
        self._audio_cache_dir = audio_cache_dir or default_audio_cache_dir()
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

    async def _upload_and_wait_segment(
        self,
        segment_path: Path,
        *,
        source_path: Path,
        label: str,
        file_index: int,
        total_files: int,
        progress_base: float,
        progress_span: float,
        max_rate_limit_retries: int,
        cooldown_seconds: int,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
        emit_progress: bool = True,
    ) -> UploadedFileInfo:
        """Upload an audio segment and poll until ``ACTIVE`` with cleanup on failure."""
        self._ensure_not_cancelled(cancel_event)
        if emit_progress:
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
            on_progress=on_progress if emit_progress else None,
            cancel_event=cancel_event,
        )
        remote_file_name = uploaded_file.name

        try:
            self._ensure_not_cancelled(cancel_event)
            if emit_progress:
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
            return await self._gemini_client.wait_until_active(
                remote_file_name,
                cancel_event=cancel_event,
            )
        except BaseException:
            if remote_file_name:
                await asyncio.shield(self._gemini_client.delete_file(remote_file_name))
            raise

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
        thinking_mode: str = "low",
        preloaded_file: UploadedFileInfo | None = None,
        on_before_generate: Callable[[], None] | None = None,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> GenerationResult:
        remote_file_name: str | None = preloaded_file.name if preloaded_file else None
        try:
            if preloaded_file is not None:
                active_file = preloaded_file
            else:
                active_file = await self._upload_and_wait_segment(
                    segment_path,
                    source_path=source_path,
                    label=label,
                    file_index=file_index,
                    total_files=total_files,
                    progress_base=progress_base,
                    progress_span=progress_span,
                    max_rate_limit_retries=max_rate_limit_retries,
                    cooldown_seconds=cooldown_seconds,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                    emit_progress=True,
                )
                remote_file_name = active_file.name

            self._ensure_not_cancelled(cancel_event)
            if on_before_generate is not None:
                on_before_generate()
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.GENERATING,
                    message=f"Transcribing and diarizing {label}...",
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
                    thinking_mode=thinking_mode,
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

    async def _transcribe_chunks_phase1(
        self,
        *,
        audio_path: Path,
        converted_mp3: Path,
        chunks: Sequence[AudioChunk],
        model: str,
        chunk_prompt_template: str,
        party_members: Sequence[PartyMember],
        campaign_glossary: str = "",
        output_language: str,
        trim_silence: bool = False,
        chunking: ChunkingConfig,
        effective_delay: int,
        retry_cooldown: int,
        thinking_mode: str = "low",
        file_index: int,
        total_files: int,
        base_progress: float,
        slice_span: float,
        on_progress: ProgressCallback | None,
        cancel_event: asyncio.Event | None,
    ) -> tuple[str, list[str], TokenUsage, bool]:
        """Run Phase 1 diarized transcription across all chunks with checkpointing."""
        fingerprint = await asyncio.to_thread(
            _compute_session_fingerprint,
            audio_path,
            model,
            chunking,
            output_language,
            trim_silence=trim_silence,
        )
        checkpoint = await asyncio.to_thread(
            self._load_checkpoint,
            fingerprint,
            audio_path.name,
            len(chunks),
        )

        previous_tail = ""
        made_api_call = False
        phase1_usage = TokenUsage()
        work_span = slice_span * 0.58
        per_chunk_span = work_span / max(len(chunks), 1)
        prefetch_task: asyncio.Task[UploadedFileInfo] | None = None
        prefetch_chunk_index: int | None = None

        try:
            for chunk in chunks:
                self._ensure_not_cancelled(cancel_event)
                start_label = format_timestamp(chunk.content_start_seconds)
                end_label = format_timestamp(chunk.end_seconds)
                chunk_base = (
                    base_progress + slice_span * 0.22 + (chunk.index - 1) * per_chunk_span
                )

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
                    phase1_usage = phase1_usage + existing.usage
                    if existing.transcript.strip():
                        previous_tail = extract_transcript_tail(existing.transcript)
                    continue

                if made_api_call and effective_delay > 0:
                    await self._wait_with_countdown(
                        effective_delay,
                        reason=(
                            f"Cooling down before Part {chunk.index}/{chunk.total_chunks} "
                            "to respect Free Tier limits"
                        ),
                        audio_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=chunk_base,
                        on_progress=on_progress,
                        cancel_event=cancel_event,
                    )

                preloaded_file: UploadedFileInfo | None = None
                if prefetch_task is not None and prefetch_chunk_index == chunk.index:
                    task_to_await = prefetch_task
                    prefetch_task = None
                    prefetch_chunk_index = None
                    preloaded_file = await task_to_await
                    await self._emit(
                        on_progress,
                        ProgressEvent(
                            stage=PipelineStage.POLLING,
                            message=(
                                f"Using pre-uploaded Paid Tier audio for Part "
                                f"{chunk.index}/{chunk.total_chunks}."
                            ),
                            file_path=audio_path,
                            file_index=file_index,
                            total_files=total_files,
                            progress=chunk_base + per_chunk_span * 0.50,
                        ),
                    )

                next_chunk = next(
                    (
                        c
                        for c in chunks
                        if c.index > chunk.index and c.index not in checkpoint.entries
                    ),
                    None,
                )

                def _start_next_prefetch(
                    candidate: AudioChunk | None = next_chunk,
                    current_span: float = per_chunk_span,
                    current_base: float = chunk_base,
                ) -> None:
                    nonlocal prefetch_task, prefetch_chunk_index
                    if (
                        chunking.is_free_tier
                        or candidate is None
                        or prefetch_task is not None
                    ):
                        return
                    next_start = format_timestamp(candidate.content_start_seconds)
                    next_end = format_timestamp(candidate.end_seconds)
                    next_label = (
                        f"'{audio_path.name}' Part {candidate.index}/{candidate.total_chunks} "
                        f"({next_start} - {next_end})"
                    )
                    prefetch_chunk_index = candidate.index
                    prefetch_task = asyncio.create_task(
                        self._upload_and_wait_segment(
                            candidate.path,
                            source_path=audio_path,
                            label=next_label,
                            file_index=file_index,
                            total_files=total_files,
                            progress_base=current_base + current_span,
                            progress_span=current_span,
                            max_rate_limit_retries=chunking.max_rate_limit_retries,
                            cooldown_seconds=retry_cooldown,
                            on_progress=on_progress,
                            cancel_event=cancel_event,
                            emit_progress=False,
                        )
                    )

                chunk_prompt = render_chunk_prompt(
                    chunk_prompt_template,
                    party_members,
                    chunk_index=chunk.index,
                    total_chunks=chunk.total_chunks,
                    overlap_seconds=chunking.overlap_seconds,
                    start_label=start_label,
                    end_label=end_label,
                    output_language=output_language,
                    campaign_glossary=campaign_glossary,
                    previous_transcript_tail=previous_tail,
                )

                chunk_result = await self._transcribe_audio_segment(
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
                    cooldown_seconds=retry_cooldown,
                    thinking_mode=thinking_mode,
                    preloaded_file=preloaded_file,
                    on_before_generate=(
                        _start_next_prefetch
                        if (not chunking.is_free_tier and next_chunk is not None)
                        else None
                    ),
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
                made_api_call = True
                phase1_usage = phase1_usage + chunk_result.usage
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.GENERATING,
                        message=(
                            f"Part {chunk.index}/{chunk.total_chunks} tokens: "
                            f"{chunk_result.usage.format_summary()}"
                        ),
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=chunk_base + per_chunk_span,
                        usage=chunk_result.usage,
                    ),
                )

                cleaned_transcript = clean_chunk_transcript(chunk_result.text)
                entry = ChunkCheckpointEntry(
                    index=chunk.index,
                    start_label=start_label,
                    end_label=end_label,
                    transcript=cleaned_transcript,
                    usage=chunk_result.usage,
                )
                checkpoint.entries[chunk.index] = entry
                await asyncio.to_thread(self._save_checkpoint, checkpoint)

                if cleaned_transcript:
                    previous_tail = extract_transcript_tail(cleaned_transcript)
        finally:
            if prefetch_task is not None:
                if not prefetch_task.done():
                    prefetch_task.cancel()
                prefetched: UploadedFileInfo | None = None
                with contextlib.suppress(BaseException):
                    prefetched = await prefetch_task
                if prefetched is not None and prefetched.name:
                    await asyncio.shield(self._gemini_client.delete_file(prefetched.name))

        ordered_entries = [checkpoint.entries[i] for i in sorted(checkpoint.entries)]
        transcript_blocks = [
            entry.transcript for entry in ordered_entries if entry.transcript.strip()
        ]
        del converted_mp3
        return fingerprint, transcript_blocks, phase1_usage, made_api_call

    async def process_file(
        self,
        audio_path: Path,
        *,
        model: str,
        summary_model: str | None = None,
        chunk_prompt_template: str = DEFAULT_CHUNK_PROMPT,
        summary_prompt_template: str = DEFAULT_SUMMARY_PROMPT,
        party_members: Sequence[PartyMember],
        campaign_glossary: str = "",
        output_language: str = "auto",
        skip_if_exists: bool = False,
        chunking: ChunkingConfig | None = None,
        phase1_thinking_mode: str = "low",
        phase2_thinking_mode: str = "default",
        trim_silence: bool = False,
        file_index: int = 1,
        total_files: int = 1,
        on_progress: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> FileResult:
        """Process a single audio file in 2 phases and write ``<stem>_notes.md``.

        Phase 1 transcribes and diarizes the audio (either in one pass or across
        silence-aligned chunks). Phase 2 generates a unified global summary from
        the complete merged transcript.

        Args:
            audio_path: Source audio file path.
            model: Gemini model identifier to invoke.
            chunk_prompt_template: Phase 1 diarized transcription prompt template.
            summary_prompt_template: Phase 2 global summary prompt template.
            party_members: Active party roster for speaker diarization.
            output_language: Desired Markdown output language or ``"auto"``.
            skip_if_exists: When ``True``, skip if ``*_notes.md`` already exists.
            chunking: Optional long-audio splitting and tier pacing configuration.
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

        effective_delay = (
            chunking.effective_request_delay_seconds
            if (chunking is not None and chunking.is_free_tier)
            else 0
        )
        max_retries = chunking.max_rate_limit_retries if chunking else 2
        retry_cooldown = chunking.request_delay_seconds if chunking is not None else 65

        with tempfile.TemporaryDirectory(prefix="dnd_scribe_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            self._ensure_not_cancelled(cancel_event)

            cache_path: Path | None = None
            converted_mp3: Path | None = None
            try:
                audio_key = _compute_audio_cache_key(
                    audio_path,
                    trim_silence=trim_silence,
                )
                candidate = self._audio_cache_dir / f"{audio_key}.mp3"
                cache_path = candidate
                if candidate.is_file() and candidate.stat().st_size > 0:
                    with contextlib.suppress(OSError):
                        os.utime(candidate, None)
                    converted_mp3 = candidate
            except OSError:
                cache_path = None
                converted_mp3 = None

            if converted_mp3 is not None:
                cache_msg = (
                    f"Reusing cached silence-trimmed mono MP3 for '{audio_path.name}' "
                    "(skipping conversion)."
                    if trim_silence
                    else f"Reusing cached mono MP3 for '{audio_path.name}' (skipping conversion)."
                )
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.CONVERTING,
                        message=cache_msg,
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.15,
                    ),
                )
            else:
                before_duration: float | None = None
                if trim_silence:
                    with contextlib.suppress(AudioConversionError):
                        probed = await self._audio_converter.get_audio_duration(audio_path)
                        if isinstance(probed, (int, float)):
                            before_duration = float(probed)
                    await self._emit(
                        on_progress,
                        ProgressEvent(
                            stage=PipelineStage.CONVERTING,
                            message=(
                                f"Converting '{audio_path.name}' to mono 64 kbps MP3 "
                                "and trimming long silences (> 2.5s)..."
                            ),
                            file_path=audio_path,
                            file_index=file_index,
                            total_files=total_files,
                            progress=base_progress + slice_span * 0.10,
                        ),
                    )
                    converted_mp3 = await self._audio_converter.convert_to_mono_mp3(
                        audio_path,
                        tmp_dir,
                        trim_silence=True,
                    )
                    if before_duration is not None:
                        with contextlib.suppress(AudioConversionError):
                            after_probed = await self._audio_converter.get_audio_duration(
                                converted_mp3
                            )
                            if isinstance(after_probed, (int, float)) and before_duration > float(
                                after_probed
                            ):
                                after_duration = float(after_probed)
                                saved_secs = before_duration - after_duration
                                saved_tokens = int(round(saved_secs * 32))
                                await self._emit(
                                    on_progress,
                                    ProgressEvent(
                                        stage=PipelineStage.CONVERTING,
                                        message=(
                                            f"Trimmed long silences: "
                                            f"{format_timestamp(before_duration)} -> "
                                            f"{format_timestamp(after_duration)} "
                                            f"(saved {format_timestamp(saved_secs)} / "
                                            f"~{saved_tokens:,} audio tokens)."
                                        ),
                                        file_path=audio_path,
                                        file_index=file_index,
                                        total_files=total_files,
                                        progress=base_progress + slice_span * 0.15,
                                    ),
                                )
                else:
                    await self._emit(
                        on_progress,
                        ProgressEvent(
                            stage=PipelineStage.CONVERTING,
                            message=f"Converting '{audio_path.name}' to mono 64 kbps MP3...",
                            file_path=audio_path,
                            file_index=file_index,
                            total_files=total_files,
                            progress=base_progress + slice_span * 0.10,
                        ),
                    )
                    converted_mp3 = await self._audio_converter.convert_to_mono_mp3(
                        audio_path,
                        tmp_dir,
                    )

                if cache_path is not None and converted_mp3.is_file():
                    try:
                        await asyncio.to_thread(_store_cached_audio, converted_mp3, cache_path)
                    except OSError as exc:
                        logger.debug("Failed to cache converted MP3 '%s': %s", cache_path, exc)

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
                        progress=base_progress + slice_span * 0.18,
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

            fingerprint: str | None = None
            made_api_call = False
            if len(chunks) > 1 and chunking is not None:
                if not chunking.is_free_tier:
                    await self._emit(
                        on_progress,
                        ProgressEvent(
                            stage=PipelineStage.SPLITTING,
                            message=(
                                "Paid Tier active: skipping inter-chunk cooldown "
                                "(chunks run back-to-back)."
                            ),
                            file_path=audio_path,
                            file_index=file_index,
                            total_files=total_files,
                            progress=base_progress + slice_span * 0.21,
                        ),
                    )
                fingerprint, transcript_blocks, phase1_usage, made_api_call = (
                    await self._transcribe_chunks_phase1(
                        audio_path=audio_path,
                        converted_mp3=converted_mp3,
                        chunks=chunks,
                        model=model,
                        chunk_prompt_template=chunk_prompt_template,
                        party_members=party_members,
                        campaign_glossary=campaign_glossary,
                        output_language=output_language,
                        trim_silence=trim_silence,
                        chunking=chunking,
                        effective_delay=effective_delay,
                        retry_cooldown=retry_cooldown,
                        thinking_mode=phase1_thinking_mode,
                        file_index=file_index,
                        total_files=total_files,
                        base_progress=base_progress,
                        slice_span=slice_span,
                        on_progress=on_progress,
                        cancel_event=cancel_event,
                    )
                )
            else:
                single_prompt = render_chunk_prompt(
                    chunk_prompt_template,
                    party_members,
                    chunk_index=1,
                    total_chunks=1,
                    output_language=output_language,
                    campaign_glossary=campaign_glossary,
                )
                single_result = await self._transcribe_audio_segment(
                    converted_mp3,
                    source_path=audio_path,
                    model=model,
                    prompt=single_prompt,
                    label=f"'{audio_path.name}'",
                    file_index=file_index,
                    total_files=total_files,
                    progress_base=base_progress + slice_span * 0.22,
                    progress_span=slice_span * 0.58,
                    max_rate_limit_retries=max_retries,
                    cooldown_seconds=retry_cooldown,
                    thinking_mode=phase1_thinking_mode,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
                made_api_call = True
                phase1_usage = single_result.usage
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.GENERATING,
                        message=(
                            f"Phase 1 transcript tokens: {phase1_usage.format_summary()}"
                        ),
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.80,
                        usage=phase1_usage,
                    ),
                )
                cleaned = clean_chunk_transcript(single_result.text)
                transcript_blocks = [cleaned] if cleaned else []

            # Phase 2: Generate unified global summary from merged transcript
            synth_progress = base_progress + slice_span * 0.84
            if made_api_call and effective_delay > 0:
                await self._wait_with_countdown(
                    effective_delay,
                    reason="Cooling down before final summary generation",
                    audio_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=synth_progress,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )

            phase2_model = (summary_model or "").strip() or model
            full_transcript = "\n\n".join(transcript_blocks)
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.SYNTHESIZING,
                    message=(
                        f"Generating global session summary for '{audio_path.name}' "
                        f"with '{phase2_model}'..."
                    ),
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=synth_progress,
                ),
            )
            summary_prompt = render_summary_prompt(
                summary_prompt_template,
                party_members,
                full_transcript,
                output_language=output_language,
                campaign_glossary=campaign_glossary,
            )
            summary_result = await self._call_with_retry(
                lambda: self._gemini_client.generate_text(
                    model=phase2_model,
                    prompt=summary_prompt,
                    thinking_mode=phase2_thinking_mode,
                ),
                max_retries=max_retries,
                cooldown_seconds=retry_cooldown,
                audio_path=audio_path,
                file_index=file_index,
                total_files=total_files,
                progress=synth_progress,
                on_progress=on_progress,
                cancel_event=cancel_event,
            )
            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.SYNTHESIZING,
                    message=(
                        f"Phase 2 summary tokens: {summary_result.usage.format_summary()}"
                    ),
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=base_progress + slice_span * 0.90,
                    usage=summary_result.usage,
                ),
            )
            total_usage = phase1_usage + summary_result.usage
            cleaned_summary = clean_summary_markdown(summary_result.text)
            markdown_notes = _assemble_session_markdown(cleaned_summary, transcript_blocks)
            if fingerprint is not None:
                await asyncio.to_thread(self._delete_checkpoint, fingerprint)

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
                _write_text_atomically,
                output_path,
                markdown_notes.rstrip() + "\n",
            )

            await self._emit(
                on_progress,
                ProgressEvent(
                    stage=PipelineStage.COMPLETED,
                    message=(
                        f"Finished '{audio_path.name}' -> '{output_path.name}' "
                        f"| Session tokens: {total_usage.format_summary()}"
                    ),
                    file_path=audio_path,
                    file_index=file_index,
                    total_files=total_files,
                    progress=file_index / max(total_files, 1),
                    usage=total_usage,
                ),
            )
            return FileResult(
                source_path=audio_path,
                output_path=output_path,
                usage=total_usage,
            )

    async def regenerate_summary(
        self,
        notes_path: Path,
        *,
        model: str,
        summary_prompt_template: str = DEFAULT_SUMMARY_PROMPT,
        party_members: Sequence[PartyMember],
        campaign_glossary: str = "",
        output_language: str = "auto",
        thinking_mode: str = "default",
        max_rate_limit_retries: int = 2,
        retry_cooldown_seconds: int = 65,
        on_progress: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> FileResult:
        """Re-run only Phase 2 summary generation on an existing ``*_notes.md`` file.

        Args:
            notes_path: Path to an existing ``*_notes.md`` Markdown file.
            model: Gemini model identifier to invoke for text-only summary synthesis.
            summary_prompt_template: Phase 2 summary prompt template.
            party_members: Active party roster for prompt rendering.
            campaign_glossary: Optional canonical NPC/location names.
            output_language: Desired Markdown output language or ``"auto"``.
            thinking_mode: Thinking configuration mode for Phase 2.
            max_rate_limit_retries: Maximum retries on transient 429 rate limits.
            retry_cooldown_seconds: Base retry delay in seconds for rate limits.
            on_progress: Optional sync or async progress callback.
            cancel_event: Optional cancellation event.

        Returns:
            ``FileResult`` containing the updated ``output_path`` and Phase 2 ``usage``.

        Raises:
            DnDScribeError: If the file does not exist or lacks a transcript section.
        """
        self._ensure_not_cancelled(cancel_event)
        if not notes_path.is_file():
            raise DnDScribeError(
                f"Notes file not found: '{notes_path}'",
                user_message=f"Could not find notes file '{notes_path.name}'.",
            )

        raw_notes = await asyncio.to_thread(notes_path.read_text, "utf-8")
        existing_transcript = extract_transcript_from_notes(raw_notes)
        if not existing_transcript:
            raise DnDScribeError(
                f"Missing diarized transcript section in '{notes_path}'.",
                user_message=(
                    "Could not find a non-empty '## 2. Cleaned Diarized Transcript' "
                    "section in this notes file."
                ),
            )

        await self._emit(
            on_progress,
            ProgressEvent(
                stage=PipelineStage.SYNTHESIZING,
                message=(
                    f"Regenerating global summary for '{notes_path.name}' "
                    f"with '{model}' (Phase 2 text-only)..."
                ),
                file_path=notes_path,
                file_index=1,
                total_files=1,
                progress=0.45,
            ),
        )
        summary_prompt = render_summary_prompt(
            summary_prompt_template,
            party_members,
            existing_transcript,
            output_language=output_language,
            campaign_glossary=campaign_glossary,
        )
        summary_result = await self._call_with_retry(
            lambda: self._gemini_client.generate_text(
                model=model,
                prompt=summary_prompt,
                thinking_mode=thinking_mode,
            ),
            max_retries=max_rate_limit_retries,
            cooldown_seconds=retry_cooldown_seconds,
            audio_path=notes_path,
            file_index=1,
            total_files=1,
            progress=0.65,
            on_progress=on_progress,
            cancel_event=cancel_event,
        )

        cleaned_summary = clean_summary_markdown(summary_result.text)
        updated_markdown = _assemble_session_markdown(cleaned_summary, [existing_transcript])

        self._ensure_not_cancelled(cancel_event)
        await self._emit(
            on_progress,
            ProgressEvent(
                stage=PipelineStage.SAVING,
                message=f"Atomically updating '{notes_path.name}'...",
                file_path=notes_path,
                file_index=1,
                total_files=1,
                progress=0.92,
            ),
        )
        await asyncio.to_thread(
            _write_text_atomically,
            notes_path,
            updated_markdown.rstrip() + "\n",
        )
        await self._emit(
            on_progress,
            ProgressEvent(
                stage=PipelineStage.COMPLETED,
                message=(
                    f"Regenerated summary in '{notes_path.name}' "
                    f"| Phase 2 tokens: {summary_result.usage.format_summary()}"
                ),
                file_path=notes_path,
                file_index=1,
                total_files=1,
                progress=1.0,
                usage=summary_result.usage,
            ),
        )
        return FileResult(
            source_path=notes_path,
            output_path=notes_path,
            usage=summary_result.usage,
        )

    async def run(
        self,
        target_path: Path,
        *,
        model: str,
        summary_model: str | None = None,
        chunk_prompt_template: str = DEFAULT_CHUNK_PROMPT,
        summary_prompt_template: str = DEFAULT_SUMMARY_PROMPT,
        party_members: Sequence[PartyMember],
        campaign_glossary: str = "",
        output_language: str = "auto",
        skip_existing_in_batch: bool = True,
        chunking: ChunkingConfig | None = None,
        phase1_thinking_mode: str = "low",
        phase2_thinking_mode: str = "default",
        trim_silence: bool = False,
        on_progress: ProgressCallback | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> BatchSummary:
        """Process a single file or batch folder of session recordings.

        Args:
            target_path: Single audio file path or directory path.
            model: Gemini model identifier to invoke.
            chunk_prompt_template: Phase 1 diarized transcription prompt template.
            summary_prompt_template: Phase 2 global summary prompt template.
            party_members: Active party roster for speaker diarization.
            output_language: Desired Markdown output language or ``"auto"``.
            skip_existing_in_batch: Whether directory mode skips files with existing notes.
            chunking: Optional long-audio chunking & tier pacing config.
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
        effective_delay = (
            chunking.effective_request_delay_seconds
            if (chunking is not None and chunking.is_free_tier)
            else 0
        )
        made_api_call_in_batch = False

        for idx, audio_path in enumerate(audio_files, start=1):
            skip_this = (
                is_batch
                and skip_existing_in_batch
                and get_output_markdown_path(audio_path).exists()
            )
            if not skip_this and made_api_call_in_batch and effective_delay > 0:
                await self._wait_with_countdown(
                    effective_delay,
                    reason=f"Cooling down before '{audio_path.name}' (Free Tier batch pacing)",
                    audio_path=audio_path,
                    file_index=idx,
                    total_files=total_files,
                    progress=(idx - 1) / max(total_files, 1),
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )

            try:
                result = await self.process_file(
                    audio_path,
                    model=model,
                    summary_model=summary_model,
                    chunk_prompt_template=chunk_prompt_template,
                    summary_prompt_template=summary_prompt_template,
                    party_members=party_members,
                    campaign_glossary=campaign_glossary,
                    output_language=output_language,
                    skip_if_exists=is_batch and skip_existing_in_batch,
                    chunking=chunking,
                    phase1_thinking_mode=phase1_thinking_mode,
                    phase2_thinking_mode=phase2_thinking_mode,
                    trim_silence=trim_silence,
                    file_index=idx,
                    total_files=total_files,
                    on_progress=on_progress,
                    cancel_event=cancel_event,
                )
                summary.results.append(result)
                summary.usage = summary.usage + result.usage
                if result.skipped:
                    summary.skipped += 1
                else:
                    summary.processed += 1
                    made_api_call_in_batch = True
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
