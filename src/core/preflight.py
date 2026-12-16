"""Pre-flight session inspection using audio duration and Gemini API model limits."""

from __future__ import annotations

import math
from pathlib import Path

from pydantic import BaseModel, Field

from src.core.audio_converter import AudioConverter
from src.core.config_manager import ChunkingConfig
from src.core.exceptions import AudioConversionError
from src.core.gemini_client import ModelInfo
from src.core.pipeline import discover_audio_files, get_output_markdown_path

GEMINI_AUDIO_TOKENS_PER_SECOND: int = 32
PROMPT_OVERHEAD_TOKENS: int = 2_500
FREE_TIER_TPM_WARNING_THRESHOLD: int = 250_000


class PreflightFileItem(BaseModel):
    """Pre-flight inspection summary for a single discovered audio file."""

    source_path: Path
    file_name: str
    output_path: Path
    output_name: str
    already_exists: bool
    will_skip: bool
    size_bytes: int
    duration_seconds: float | None = None
    estimated_audio_tokens: int | None = None
    estimated_chunks: int = 1
    estimated_requests: int = 1
    max_request_tokens: int | None = None
    exceeds_model_context: bool = False
    exceeds_free_tier_tpm: bool = False


class PreflightReport(BaseModel):
    """Aggregated pre-flight queue, token estimates, and Gemini API context report."""

    target_path: Path
    is_batch: bool
    model_id: str = ""
    model_input_token_limit: int | None = None
    model_output_token_limit: int | None = None
    files: list[PreflightFileItem] = Field(default_factory=list)
    total_files: int = 0
    pending_files: int = 0
    skipped_files: int = 0
    total_estimated_requests: int = 0
    total_estimated_duration_seconds: float = 0.0
    warnings: list[str] = Field(default_factory=list)


def _estimate_chunks(duration_seconds: float, chunking: ChunkingConfig | None) -> int:
    if chunking is None or not chunking.enabled:
        return 1
    chunk_seconds = max(60.0, chunking.chunk_duration_minutes * 60.0)
    if duration_seconds <= chunk_seconds:
        return 1
    return max(2, math.ceil(duration_seconds / chunk_seconds))


async def inspect_input_target(
    target_path: Path,
    *,
    overwrite_existing: bool = False,
    chunking: ChunkingConfig | None = None,
    model_info: ModelInfo | None = None,
    audio_converter: AudioConverter | None = None,
) -> PreflightReport:
    """Inspect a selected file or folder and estimate token/request usage.

    Args:
        target_path: Selected audio file or directory path.
        overwrite_existing: Whether batch mode should reprocess files with existing notes.
        chunking: Optional long-audio splitting settings.
        model_info: Live Gemini API model metadata providing ``input_token_limit``.
        audio_converter: Optional audio converter used to probe recording durations.

    Returns:
        ``PreflightReport`` describing every file, skip status, and API limit warnings.
    """
    converter = audio_converter or AudioConverter()
    is_batch = target_path.is_dir()
    audio_files = discover_audio_files(target_path)

    input_limit = model_info.input_token_limit if model_info else None
    output_limit = model_info.output_token_limit if model_info else None
    model_id = model_info.id if model_info else ""

    items: list[PreflightFileItem] = []
    warnings: list[str] = []
    pending_count = 0
    skipped_count = 0
    total_requests = 0
    total_duration = 0.0
    any_exceeds_model = False
    any_exceeds_free_tpm = False

    for audio_path in audio_files:
        output_path = get_output_markdown_path(audio_path)
        already_exists = output_path.exists()
        will_skip = is_batch and already_exists and not overwrite_existing
        size_bytes = audio_path.stat().st_size if audio_path.is_file() else 0

        duration: float | None = None
        try:
            duration = await converter.get_audio_duration(audio_path)
        except AudioConversionError:
            duration = None

        est_audio_tokens: int | None = None
        est_chunks = 1
        est_requests = 0 if will_skip else 1
        max_req_tokens: int | None = None
        exceeds_model = False
        exceeds_free_tpm = False

        if duration is not None:
            total_duration += duration
            est_audio_tokens = int(round(duration * GEMINI_AUDIO_TOKENS_PER_SECOND))
            est_chunks = _estimate_chunks(duration, chunking)
            if not will_skip:
                est_requests = est_chunks + 1

            if chunking is not None and chunking.enabled and est_chunks > 1:
                per_chunk_secs = (
                    chunking.chunk_duration_minutes * 60.0 + chunking.overlap_seconds
                )
                max_req_tokens = (
                    int(round(per_chunk_secs * GEMINI_AUDIO_TOKENS_PER_SECOND))
                    + PROMPT_OVERHEAD_TOKENS
                )
            else:
                max_req_tokens = est_audio_tokens + PROMPT_OVERHEAD_TOKENS

            if input_limit is not None and max_req_tokens > input_limit:
                exceeds_model = True
                any_exceeds_model = True

            is_free_tier = chunking.is_free_tier if chunking is not None else True
            if (
                is_free_tier
                and max_req_tokens > FREE_TIER_TPM_WARNING_THRESHOLD
                and not (chunking is not None and chunking.enabled)
            ):
                exceeds_free_tpm = True
                any_exceeds_free_tpm = True

        if will_skip:
            skipped_count += 1
        else:
            pending_count += 1
            total_requests += est_requests

        items.append(
            PreflightFileItem(
                source_path=audio_path,
                file_name=audio_path.name,
                output_path=output_path,
                output_name=output_path.name,
                already_exists=already_exists,
                will_skip=will_skip,
                size_bytes=size_bytes,
                duration_seconds=duration,
                estimated_audio_tokens=est_audio_tokens,
                estimated_chunks=est_chunks,
                estimated_requests=est_requests,
                max_request_tokens=max_req_tokens,
                exceeds_model_context=exceeds_model,
                exceeds_free_tier_tpm=exceeds_free_tpm,
            )
        )

    if any_exceeds_model and input_limit is not None:
        warnings.append(
            f"One or more recordings exceed {model_id or 'the selected model'}'s "
            f"input limit ({input_limit:,} tokens). Enable Free Tier chunking to split them."
        )
    if any_exceeds_free_tpm:
        warnings.append(
            "Estimated request size exceeds 250K tokens (~2h+ audio). "
            "If you use the Gemini Free Tier, enable Free Tier chunking (60 min chunks)."
        )

    return PreflightReport(
        target_path=target_path,
        is_batch=is_batch,
        model_id=model_id,
        model_input_token_limit=input_limit,
        model_output_token_limit=output_limit,
        files=items,
        total_files=len(items),
        pending_files=pending_count,
        skipped_files=skipped_count,
        total_estimated_requests=total_requests,
        total_estimated_duration_seconds=total_duration,
        warnings=warnings,
    )
