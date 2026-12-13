"""Async single-file and batch session transcription pipeline."""

from __future__ import annotations

import asyncio
import inspect
import tempfile
from collections.abc import Awaitable, Callable, Sequence
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field

from src.core.audio_converter import (
    SUPPORTED_AUDIO_EXTENSIONS,
    AudioConverter,
    is_supported_audio_file,
)
from src.core.config_manager import PartyMember
from src.core.exceptions import (
    AudioConversionError,
    AuthenticationError,
    DnDScribeError,
    PipelineCancelledError,
    RateLimitError,
)
from src.core.gemini_client import GeminiClient
from src.core.prompts import render_system_prompt


class PipelineStage(str, Enum):
    """Lifecycle stages reported during pipeline execution."""

    DISCOVERING = "discovering"
    SKIPPED = "skipped"
    CONVERTING = "converting"
    UPLOADING = "uploading"
    POLLING = "polling"
    GENERATING = "generating"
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


class TranscriptionPipeline:
    """Orchestrates conversion, upload, polling, generation, saving, and cleanup."""

    def __init__(
        self,
        gemini_client: GeminiClient,
        audio_converter: AudioConverter | None = None,
    ) -> None:
        """Initialize the transcription pipeline.

        Args:
            gemini_client: Configured Gemini API client wrapper.
            audio_converter: Optional converter instance (defaults to ``AudioConverter()``).
        """
        self._gemini_client = gemini_client
        self._audio_converter = audio_converter or AudioConverter()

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

    async def process_file(
        self,
        audio_path: Path,
        *,
        model: str,
        prompt_template: str,
        party_members: Sequence[PartyMember],
        skip_if_exists: bool = False,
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

        rendered_prompt = render_system_prompt(prompt_template, party_members)
        remote_file_name: str | None = None
        base_progress = (file_index - 1) / max(total_files, 1)
        slice_span = 1.0 / max(total_files, 1)

        with tempfile.TemporaryDirectory(prefix="dnd_scribe_") as tmp_dir_str:
            tmp_dir = Path(tmp_dir_str)
            try:
                self._ensure_not_cancelled(cancel_event)
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.CONVERTING,
                        message=f"Converting '{audio_path.name}' to mono 64 kbps MP3...",
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.15,
                    ),
                )
                converted_mp3 = await self._audio_converter.convert_to_mono_mp3(
                    audio_path,
                    tmp_dir,
                )

                self._ensure_not_cancelled(cancel_event)
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.UPLOADING,
                        message=f"Uploading '{converted_mp3.name}' to Gemini Files API...",
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.35,
                    ),
                )
                uploaded_file = await self._gemini_client.upload_audio(converted_mp3)
                remote_file_name = uploaded_file.name

                self._ensure_not_cancelled(cancel_event)
                await self._emit(
                    on_progress,
                    ProgressEvent(
                        stage=PipelineStage.POLLING,
                        message=f"Waiting for Gemini to process '{audio_path.name}'...",
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.55,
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
                        message=(
                            f"Generating summary and diarized transcript for '{audio_path.name}'..."
                        ),
                        file_path=audio_path,
                        file_index=file_index,
                        total_files=total_files,
                        progress=base_progress + slice_span * 0.75,
                    ),
                )
                markdown_notes = await self._gemini_client.generate_session_notes(
                    model=model,
                    uploaded_file=active_file,
                    prompt=rendered_prompt,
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
                        progress=base_progress + slice_span * 0.90,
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
            finally:
                if remote_file_name:
                    await self._emit(
                        on_progress,
                        ProgressEvent(
                            stage=PipelineStage.CLEANING_UP,
                            message=f"Cleaning up remote file for '{audio_path.name}'...",
                            file_path=audio_path,
                            file_index=file_index,
                            total_files=total_files,
                            progress=file_index / max(total_files, 1),
                        ),
                    )
                    await asyncio.shield(self._gemini_client.delete_file(remote_file_name))

    async def run(
        self,
        target_path: Path,
        *,
        model: str,
        prompt_template: str,
        party_members: Sequence[PartyMember],
        skip_existing_in_batch: bool = True,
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
                    skip_if_exists=is_batch and skip_existing_in_batch,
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
