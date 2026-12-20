"""Google Gemini API client wrapper for model discovery, Files API, and generation."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field

from src.core.config_manager import redact_secret
from src.core.exceptions import (
    AuthenticationError,
    GeminiError,
    GeminiServiceError,
    PipelineCancelledError,
    RateLimitError,
)

logger = logging.getLogger(__name__)

MIN_GEMINI_MAJOR_VERSION: int = 4
MIN_TRANSCRIPTION_INPUT_TOKENS: int = 100_000
_POLICY_BLOCK_REASONS: frozenset[str] = frozenset(
    {
        "RECITATION",
        "SAFETY",
        "PROHIBITED_CONTENT",
        "BLOCKLIST",
        "SPII",
        "MODEL_ARMOR",
    }
)

_GEMINI_VERSION_PATTERN = re.compile(r"^gemini-(\d+)(?:\.(\d+))?(?:-|$)", re.IGNORECASE)
_PREVIEW_OR_DATED_PATTERNS = (
    re.compile(r"(?:^|-)(?:preview|exp|alpha|beta)(?:-|$)"),
    re.compile(r"-\d{2}-\d{2,4}(?:-|$)"),
    re.compile(r"-\d{4}-\d{2}(?:-\d{2})?(?:-|$)"),
    re.compile(r"-\d{3,4}$"),
)
_UNSUITABLE_MODALITY_PATTERN = re.compile(
    r"(?:^|[-_\s])(?:image|imagen|veo|tts|native-audio|robotics|computer-use|"
    r"embedding|vision|customtools|live)(?:$|[-_\s])"
)


class ModelInfo(BaseModel):
    """Metadata for a Gemini model supporting content generation."""

    id: str
    name: str
    display_name: str
    description: str = ""
    input_token_limit: int | None = None
    output_token_limit: int | None = None


def parse_gemini_version(model_id: str) -> tuple[int, int] | None:
    """Extract ``(major, minor)`` version numbers from a Gemini model ID.

    Args:
        model_id: Normalized model identifier (without leading ``models/``).

    Returns:
        ``(major, minor)`` tuple when ``model_id`` starts with ``gemini-<N>``, else ``None``.
    """
    match = _GEMINI_VERSION_PATTERN.match(model_id.strip())
    if not match:
        return None
    major = int(match.group(1))
    minor = int(match.group(2)) if match.group(2) is not None else 0
    return (major, minor)


def is_preview_or_dated_model(model_id: str) -> bool:
    """Return ``True`` when ``model_id`` identifies a preview, experimental, or dated build.

    Args:
        model_id: Normalized model identifier.

    Returns:
        ``True`` for preview, experimental, dated snapshot, or pinned revision IDs.
    """
    lowered = model_id.strip().lower()
    return any(pattern.search(lowered) for pattern in _PREVIEW_OR_DATED_PATTERNS)


def is_suitable_transcription_model(
    model: ModelInfo,
    *,
    min_major_version: int = MIN_GEMINI_MAJOR_VERSION,
    include_preview_and_dated: bool = False,
) -> bool:
    """Determine whether a Gemini model is suitable for long audio transcription.

    Args:
        model: Candidate model metadata returned by ``list_generate_content_models()``.
        min_major_version: Minimum Gemini major version (defaults to ``4``).
        include_preview_and_dated: Whether preview, experimental, dated, or deprecated
            builds should be included.

    Returns:
        ``True`` if the model satisfies version, modality, context, and stability checks.
    """
    version = parse_gemini_version(model.id)
    if version is None or version[0] < min_major_version:
        return False

    searchable = f"{model.id} {model.display_name}".lower()
    if _UNSUITABLE_MODALITY_PATTERN.search(searchable):
        return False

    if not include_preview_and_dated and "deprecated" in model.description.lower():
        return False

    if (
        model.input_token_limit is not None
        and model.input_token_limit < MIN_TRANSCRIPTION_INPUT_TOKENS
    ):
        return False

    return include_preview_and_dated or not is_preview_or_dated_model(model.id)


def filter_transcription_models(
    models: Sequence[ModelInfo],
    *,
    min_major_version: int = MIN_GEMINI_MAJOR_VERSION,
    include_preview_and_dated: bool = False,
) -> list[ModelInfo]:
    """Filter and sort models suitable for TTRPG session transcription.

    Args:
        models: Full list of ``generateContent`` models.
        min_major_version: Minimum Gemini major version (defaults to ``4``).
        include_preview_and_dated: Whether to include preview, experimental, or dated models.

    Returns:
        Filtered list sorted with newest Gemini versions and stable releases first.
    """
    filtered = [
        model
        for model in models
        if is_suitable_transcription_model(
            model,
            min_major_version=min_major_version,
            include_preview_and_dated=include_preview_and_dated,
        )
    ]

    def sort_key(model: ModelInfo) -> tuple[int, int, bool, bool, str, str]:
        version = parse_gemini_version(model.id) or (0, 0)
        return (
            -version[0],
            -version[1],
            "deprecated" in model.description.lower(),
            is_preview_or_dated_model(model.id),
            model.display_name.casefold(),
            model.id.casefold(),
        )

    filtered.sort(key=sort_key)
    return filtered


class TokenUsage(BaseModel):
    """Token consumption metrics extracted from a Gemini API response."""

    prompt_tokens: int = 0
    candidates_tokens: int = 0
    thoughts_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0

    def __add__(self, other: TokenUsage) -> TokenUsage:
        """Return the element-wise sum of two ``TokenUsage`` records."""
        return TokenUsage(
            prompt_tokens=self.prompt_tokens + other.prompt_tokens,
            candidates_tokens=self.candidates_tokens + other.candidates_tokens,
            thoughts_tokens=self.thoughts_tokens + other.thoughts_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
        )

    def format_summary(self) -> str:
        """Format token counts into a concise human-readable log summary."""
        parts = [
            f"in={self.prompt_tokens:,}",
            f"out={self.candidates_tokens:,}",
            f"thoughts={self.thoughts_tokens:,}",
        ]
        if self.cached_tokens > 0:
            parts.append(f"cached={self.cached_tokens:,}")
        parts.append(f"total={self.total_tokens:,}")
        return " | ".join(parts)


class GenerationResult(BaseModel):
    """Generated text response bundled with token usage metadata."""

    text: str
    usage: TokenUsage = Field(default_factory=TokenUsage)


class UploadedFileInfo(BaseModel):
    """Metadata wrapper for a file uploaded to the Gemini Files API."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    name: str
    state: str
    mime_type: str | None = None
    raw_file: Any = Field(default=None, exclude=True)


def _extract_state_name(file_obj: Any) -> str:
    state = getattr(file_obj, "state", None)
    if state is None:
        return "STATE_UNSPECIFIED"
    name = getattr(state, "name", None)
    return str(name) if name is not None else str(state)


def _normalize_model_id(model_name: str) -> str:
    return model_name.removeprefix("models/")


def _safe_nonneg_int(value: Any) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


def _extract_usage_metadata(response: Any) -> TokenUsage:
    meta = getattr(response, "usage_metadata", None)
    if meta is None:
        return TokenUsage()
    prompt = _safe_nonneg_int(getattr(meta, "prompt_token_count", None))
    candidates = _safe_nonneg_int(getattr(meta, "candidates_token_count", None))
    thoughts = _safe_nonneg_int(getattr(meta, "thoughts_token_count", None))
    cached = _safe_nonneg_int(getattr(meta, "cached_content_token_count", None))
    total = _safe_nonneg_int(getattr(meta, "total_token_count", None))
    if total == 0 and (prompt or candidates or thoughts):
        total = prompt + candidates + thoughts
    return TokenUsage(
        prompt_tokens=prompt,
        candidates_tokens=candidates,
        thoughts_tokens=thoughts,
        cached_tokens=cached,
        total_tokens=total,
    )


def _build_thinking_candidates(
    thinking_mode: str,
) -> list[tuple[str, types.ThinkingConfig | None]]:
    normalized = thinking_mode.strip().lower()
    if normalized == "off":
        return [
            ("budget=0", types.ThinkingConfig(thinking_budget=0)),
            ("level=MINIMAL", types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL)),
            ("level=LOW", types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)),
            ("default", None),
        ]
    if normalized == "low":
        return [
            ("level=LOW", types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW)),
            ("default", None),
        ]
    if normalized == "high":
        return [
            ("level=HIGH", types.ThinkingConfig(thinking_level=types.ThinkingLevel.HIGH)),
            ("default", None),
        ]
    return [("default", None)]


def _is_thinking_config_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    status = str(getattr(exc, "status", "") or "").upper()
    msg = str(exc).lower()
    is_bad_request = code == 400 or "INVALID_ARGUMENT" in status or "400" in msg
    if not is_bad_request:
        return False
    return any(term in msg for term in ("thinking", "budget", "thinking_level"))


def _normalize_reason(value: Any) -> str:
    if value is None:
        return ""
    name = getattr(value, "name", None)
    raw = str(name if name is not None else value).strip()
    if "." in raw:
        raw = raw.rsplit(".", 1)[-1]
    return raw.upper()


def _extract_response_diagnostics(response: Any) -> dict[str, Any]:
    candidates = getattr(response, "candidates", None) or []
    finish_reason = ""
    total_parts = 0
    thought_parts = 0

    if candidates:
        first = candidates[0]
        finish_reason = _normalize_reason(getattr(first, "finish_reason", None))
        content = getattr(first, "content", None)
        parts = getattr(content, "parts", None) or []
        total_parts = len(parts)
        for part in parts:
            if getattr(part, "thought", False) is True:
                thought_parts += 1

    feedback = getattr(response, "prompt_feedback", None)
    block_reason = _normalize_reason(getattr(feedback, "block_reason", None))
    block_message = str(getattr(feedback, "block_reason_message", "") or "").strip()

    return {
        "finish_reason": finish_reason,
        "block_reason": block_reason,
        "block_reason_message": block_message,
        "total_parts": total_parts,
        "thought_parts": thought_parts,
        "usage": _extract_usage_metadata(response),
    }


def _format_empty_response_messages(
    target_model: str,
    base_empty_message: str,
    diag: dict[str, Any],
    thinking_label: str,
) -> tuple[str, str]:
    finish_reason: str = diag["finish_reason"]
    block_reason: str = diag["block_reason"]
    block_message: str = diag["block_reason_message"]
    total_parts: int = diag["total_parts"]
    thought_parts: int = diag["thought_parts"]
    usage: TokenUsage = diag["usage"]

    reason_label = finish_reason or block_reason or "UNKNOWN"
    detail_bits = [
        f"model={target_model}",
        f"finish_reason={reason_label}",
        f"thinking={thinking_label}",
    ]
    if block_reason and finish_reason:
        detail_bits.append(f"block_reason={block_reason}")
    if total_parts > 0 and thought_parts == total_parts:
        detail_bits.append("thought_parts_only=true")
    if usage.total_tokens > 0:
        detail_bits.append(f"tokens: {usage.format_summary()}")

    details = ", ".join(detail_bits)
    tech_msg = f"Model '{target_model}' returned an empty response ({details})."

    if finish_reason == "RECITATION":
        user_msg = (
            "Gemini blocked this response with finish_reason=RECITATION "
            "(copyright/recitation filter). This commonly happens with published "
            "podcasts (such as The Adventure Zone) rather than private tabletop recordings."
        )
    elif block_reason or finish_reason in _POLICY_BLOCK_REASONS:
        extra = f": {block_message}" if block_message else "."
        user_msg = (
            f"Gemini blocked this response ({details}){extra}"
        )
    else:
        thought_note = (
            " Only internal thought parts were returned."
            if total_parts > 0 and thought_parts == total_parts
            else ""
        )
        user_msg = f"{base_empty_message} ({details}).{thought_note}"

    return tech_msg, user_msg


class GeminiClient:
    """Async-friendly wrapper around the ``google-genai`` SDK."""

    def __init__(
        self,
        api_key: str,
        *,
        client_factory: Callable[[str], Any] | None = None,
        poll_interval_seconds: float = 5.0,
        poll_timeout_seconds: float = 900.0,
    ) -> None:
        """Initialize the Gemini API client wrapper.

        Args:
            api_key: Google Gemini API key.
            client_factory: Optional factory for dependency injection in tests.
            poll_interval_seconds: Interval between Files API polling checks.
            poll_timeout_seconds: Maximum wait time for server-side file processing.

        Raises:
            AuthenticationError: If ``api_key`` is empty.
        """
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise AuthenticationError(
                "Gemini API key is empty.",
                user_message=(
                    "Please enter and save a valid Gemini API key in Settings before continuing."
                ),
            )

        self._api_key = cleaned_key
        self._poll_interval_seconds = poll_interval_seconds
        self._poll_timeout_seconds = poll_timeout_seconds
        factory = client_factory or (lambda key: genai.Client(api_key=key))
        self._client: Any = factory(cleaned_key)

    def _sanitize(self, text: str) -> str:
        return redact_secret(text, self._api_key)

    def _map_error(self, exc: Exception, context: str) -> GeminiError:
        if isinstance(exc, GeminiError):
            return exc

        raw_msg = self._sanitize(str(exc))
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "").upper()
        upper_msg = raw_msg.upper()

        is_rate_limit = (
            code == 429
            or "RESOURCE_EXHAUSTED" in status
            or "RESOURCE_EXHAUSTED" in upper_msg
            or "RATE LIMIT" in upper_msg
            or "QUOTA" in upper_msg
        )
        if is_rate_limit:
            return RateLimitError(
                f"{context}: {raw_msg}",
                user_message=(
                    "Gemini API quota or rate limit reached (429). "
                    "Please wait a moment, reduce batch size, or try another model."
                ),
            )

        is_auth_error = (
            code in (401, 403)
            or "UNAUTHENTICATED" in status
            or "PERMISSION_DENIED" in status
            or "API_KEY_INVALID" in upper_msg
            or "API KEY NOT VALID" in upper_msg
            or "PERMISSION_DENIED" in upper_msg
        )
        if is_auth_error:
            return AuthenticationError(
                f"{context}: {raw_msg}",
                user_message=(
                    "Gemini API authentication failed. Verify your API key in Settings."
                ),
            )

        status_code = code if isinstance(code, int) else None
        is_overloaded = (
            status_code == 503
            or "UNAVAILABLE" in status
            or "UNAVAILABLE" in upper_msg
            or "HIGH DEMAND" in upper_msg
            or "OVERLOADED" in upper_msg
        )
        is_transient_5xx = (
            is_overloaded
            or (status_code is not None and status_code in (500, 502, 504))
            or any(marker in status for marker in ("INTERNAL", "DEADLINE_EXCEEDED"))
            or any(marker in upper_msg for marker in ("INTERNAL", "DEADLINE_EXCEEDED"))
        )
        if is_overloaded:
            return GeminiServiceError(
                f"{context} (HTTP {status_code or 503}): {raw_msg}",
                user_message=(
                    "Gemini model is temporarily overloaded (503 UNAVAILABLE). "
                    "High-demand spikes are usually brief — retry shortly or try "
                    "another Gemini 4 model."
                ),
                is_transient=True,
                status_code=status_code or 503,
            )

        if is_transient_5xx:
            return GeminiServiceError(
                f"{context} (HTTP {status_code or '5xx'}): {raw_msg}",
                user_message=(
                    f"Gemini API returned a temporary server error "
                    f"(HTTP {status_code or '5xx'}). Please retry in a moment."
                ),
                is_transient=True,
                status_code=status_code,
            )

        if isinstance(exc, genai_errors.APIError):
            return GeminiServiceError(
                f"{context} (HTTP {code}): {raw_msg}",
                user_message=f"{context} failed due to a Gemini API error: {raw_msg}",
                status_code=status_code,
            )

        return GeminiServiceError(
            f"{context}: {raw_msg}",
            user_message=f"{context} failed: {raw_msg}",
        )

    async def list_generate_content_models(self) -> list[ModelInfo]:
        """Fetch models from the Gemini API that support ``generateContent``.

        Returns:
            Sorted list of available ``ModelInfo`` entries.

        Raises:
            AuthenticationError: If the API key is rejected.
            RateLimitError: If quota is exceeded while listing models.
            GeminiServiceError: On unexpected network or server errors.
        """
        try:
            raw_models = await asyncio.to_thread(lambda: list(self._client.models.list()))
        except Exception as exc:
            raise self._map_error(exc, "Listing Gemini models") from exc

        models: list[ModelInfo] = []
        for item in raw_models:
            supported_actions = (
                getattr(item, "supported_actions", None)
                or getattr(item, "supported_generation_methods", None)
                or []
            )
            if "generateContent" not in supported_actions:
                continue

            raw_name = str(getattr(item, "name", "") or "").strip()
            if not raw_name:
                continue

            model_id = _normalize_model_id(raw_name)
            display_name = str(getattr(item, "display_name", "") or model_id).strip()
            description = str(getattr(item, "description", "") or "").strip()
            input_limit = getattr(item, "input_token_limit", None)
            output_limit = getattr(item, "output_token_limit", None)

            models.append(
                ModelInfo(
                    id=model_id,
                    name=raw_name,
                    display_name=display_name,
                    description=description,
                    input_token_limit=input_limit if isinstance(input_limit, int) else None,
                    output_token_limit=output_limit if isinstance(output_limit, int) else None,
                )
            )

        models.sort(
            key=lambda m: (
                not m.id.lower().startswith("gemini"),
                m.display_name.casefold(),
                m.id.casefold(),
            )
        )
        return models

    async def get_model_info(self, model_id: str) -> ModelInfo | None:
        """Fetch live metadata (including token limits) for a single Gemini model.

        Args:
            model_id: Normalized model identifier (e.g. ``"gemini-4-hydrogen"``).

        Returns:
            ``ModelInfo`` populated from the Google Gemini API, or ``None`` if empty ID.
        """
        cleaned = _normalize_model_id(model_id.strip())
        if not cleaned:
            return None

        resource_name = f"models/{cleaned}"
        try:
            item = await asyncio.to_thread(lambda: self._client.models.get(model=resource_name))
        except Exception as exc:
            raise self._map_error(exc, f"Fetching metadata for '{cleaned}'") from exc

        raw_name = str(getattr(item, "name", "") or resource_name).strip()
        normalized = _normalize_model_id(raw_name)
        display_name = str(getattr(item, "display_name", "") or normalized).strip()
        description = str(getattr(item, "description", "") or "").strip()
        input_limit = getattr(item, "input_token_limit", None)
        output_limit = getattr(item, "output_token_limit", None)

        return ModelInfo(
            id=normalized,
            name=raw_name,
            display_name=display_name,
            description=description,
            input_token_limit=input_limit if isinstance(input_limit, int) else None,
            output_token_limit=output_limit if isinstance(output_limit, int) else None,
        )

    async def upload_audio(self, file_path: Path) -> UploadedFileInfo:
        """Upload a local audio file to the Gemini Files API.

        Args:
            file_path: Path to the converted MP3 file.

        Returns:
            Metadata for the uploaded remote file.
        """
        try:
            remote = await asyncio.to_thread(
                lambda: self._client.files.upload(file=str(file_path))
            )
        except Exception as exc:
            raise self._map_error(exc, f"Uploading '{file_path.name}'") from exc

        return UploadedFileInfo(
            name=str(getattr(remote, "name", "")),
            state=_extract_state_name(remote),
            mime_type=getattr(remote, "mime_type", None),
            raw_file=remote,
        )

    async def wait_until_active(
        self,
        file_name: str,
        *,
        on_poll: Callable[[str], None] | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> UploadedFileInfo:
        """Poll a remote Gemini file until its state reaches ``ACTIVE``.

        Args:
            file_name: Remote Gemini Files API resource name.
            on_poll: Optional callback invoked with the current state on each poll.
            cancel_event: Optional cancellation event to interrupt waiting cleanly.

        Returns:
            Updated ``UploadedFileInfo`` once ``ACTIVE``.

        Raises:
            PipelineCancelledError: If ``cancel_event`` is set while polling.
            GeminiServiceError: If server processing fails or times out.
        """
        deadline = time.monotonic() + self._poll_timeout_seconds

        while True:
            if cancel_event is not None and cancel_event.is_set():
                raise PipelineCancelledError("Session processing cancelled by user.")

            try:
                remote = await asyncio.to_thread(
                    lambda: self._client.files.get(name=file_name)
                )
            except Exception as exc:
                raise self._map_error(exc, f"Checking status of '{file_name}'") from exc

            state = _extract_state_name(remote)
            if on_poll is not None:
                on_poll(state)

            if state == "ACTIVE":
                return UploadedFileInfo(
                    name=str(getattr(remote, "name", file_name)),
                    state=state,
                    mime_type=getattr(remote, "mime_type", None),
                    raw_file=remote,
                )

            if state != "PROCESSING":
                raise GeminiServiceError(
                    f"Gemini file processing failed for '{file_name}' with state '{state}'.",
                    user_message=(
                        f"Gemini could not process the uploaded audio (state: {state})."
                    ),
                )

            if time.monotonic() >= deadline:
                raise GeminiServiceError(
                    f"Timed out waiting for Gemini file '{file_name}' to become ACTIVE.",
                    user_message="Timed out waiting for Gemini to process the audio file.",
                )

            if cancel_event is None:
                await asyncio.sleep(self._poll_interval_seconds)
            else:
                try:
                    await asyncio.wait_for(
                        cancel_event.wait(),
                        timeout=self._poll_interval_seconds,
                    )
                    raise PipelineCancelledError("Session processing cancelled by user.")
                except asyncio.TimeoutError:
                    pass

    async def _generate_from_contents(
        self,
        model: str,
        contents: list[Any],
        *,
        context: str,
        empty_message: str,
        thinking_mode: str = "default",
    ) -> GenerationResult:
        target_model = _normalize_model_id(model.strip())
        if not target_model:
            raise GeminiServiceError(
                "No Gemini model selected.",
                user_message="Please select a Gemini model in Settings before running.",
            )

        candidates = _build_thinking_candidates(thinking_mode)
        for idx, (label, thinking_cfg) in enumerate(candidates):
            has_next = idx < len(candidates) - 1
            try:
                if thinking_cfg is None:
                    response = await asyncio.to_thread(
                        lambda: self._client.models.generate_content(
                            model=target_model,
                            contents=contents,
                        )
                    )
                else:
                    gen_cfg = types.GenerateContentConfig(thinking_config=thinking_cfg)
                    response = await asyncio.to_thread(
                        self._client.models.generate_content,
                        model=target_model,
                        contents=contents,
                        config=gen_cfg,
                    )
            except Exception as exc:
                if has_next and _is_thinking_config_error(exc):
                    next_label = candidates[idx + 1][0]
                    logger.warning(
                        "Model '%s' rejected thinking config (%s); falling back to %s: %s",
                        target_model,
                        label,
                        next_label,
                        self._sanitize(str(exc)),
                    )
                    continue
                raise self._map_error(exc, f"{context} with '{target_model}'") from exc

            text = str(getattr(response, "text", "") or "").strip()
            if text:
                return GenerationResult(text=text, usage=_extract_usage_metadata(response))

            diag = _extract_response_diagnostics(response)
            is_policy_block = (
                bool(diag["block_reason"]) or diag["finish_reason"] in _POLICY_BLOCK_REASONS
            )
            if has_next and not is_policy_block:
                next_label = candidates[idx + 1][0]
                logger.warning(
                    "Model '%s' returned empty text with thinking (%s, finish_reason=%s); "
                    "falling back to %s",
                    target_model,
                    label,
                    diag["finish_reason"] or "UNKNOWN",
                    next_label,
                )
                continue

            tech_msg, user_msg = _format_empty_response_messages(
                target_model,
                empty_message,
                diag,
                label,
            )
            raise GeminiServiceError(tech_msg, user_message=user_msg)

        raise GeminiServiceError(
            f"Model '{target_model}' returned an empty response.",
            user_message=empty_message,
        )

    async def generate_session_notes(
        self,
        model: str,
        uploaded_file: UploadedFileInfo,
        prompt: str,
        *,
        thinking_mode: str = "default",
    ) -> GenerationResult:
        """Generate structured Markdown notes from an active Gemini file and prompt.

        Args:
            model: Gemini model identifier (for example ``"gemini-4-hydrogen"``).
            uploaded_file: Active remote file returned by ``wait_until_active``.
            prompt: Rendered prompt text including party roster details.
            thinking_mode: Thinking configuration mode (``"off"``, ``"low"``,
                ``"default"``, or ``"high"``).

        Returns:
            ``GenerationResult`` containing generated Markdown and token usage.

        Raises:
            GeminiServiceError: If generation fails or returns empty text.
        """
        file_arg = (
            uploaded_file.raw_file
            if uploaded_file.raw_file is not None
            else uploaded_file.name
        )
        return await self._generate_from_contents(
            model,
            [file_arg, prompt],
            context="Generating notes",
            empty_message="Gemini returned an empty response for this audio file.",
            thinking_mode=thinking_mode,
        )

    async def generate_text(
        self,
        model: str,
        prompt: str,
        *,
        thinking_mode: str = "default",
    ) -> GenerationResult:
        """Run text-only generation (for example, Phase 2 session summary synthesis).

        Args:
            model: Gemini model identifier to invoke.
            prompt: Rendered text prompt.
            thinking_mode: Thinking configuration mode (``"off"``, ``"low"``,
                ``"default"``, or ``"high"``).

        Returns:
            ``GenerationResult`` containing generated Markdown/text and token usage.

        Raises:
            GeminiServiceError: If generation fails or returns empty text.
        """
        return await self._generate_from_contents(
            model,
            [prompt],
            context="Synthesizing session summary",
            empty_message="Gemini returned an empty summary synthesis response.",
            thinking_mode=thinking_mode,
        )

    async def delete_file(self, file_name: str) -> None:
        """Delete an uploaded file from the Gemini Files API as best-effort cleanup.

        Args:
            file_name: Remote Gemini file resource name.
        """
        if not file_name:
            return
        try:
            await asyncio.to_thread(lambda: self._client.files.delete(name=file_name))
        except Exception as exc:
            logger.warning(
                "Failed to delete remote Gemini file '%s': %s",
                file_name,
                self._sanitize(str(exc)),
            )
