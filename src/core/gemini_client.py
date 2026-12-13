"""Google Gemini API client wrapper for model discovery, Files API, and generation."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from google import genai
from google.genai import errors as genai_errors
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


class ModelInfo(BaseModel):
    """Metadata for a Gemini model supporting content generation."""

    id: str
    name: str
    display_name: str
    input_token_limit: int | None = None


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

        if isinstance(exc, genai_errors.APIError):
            return GeminiServiceError(
                f"{context} (HTTP {code}): {raw_msg}",
                user_message=f"{context} failed due to a Gemini API error: {raw_msg}",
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
            input_limit = getattr(item, "input_token_limit", None)

            models.append(
                ModelInfo(
                    id=model_id,
                    name=raw_name,
                    display_name=display_name,
                    input_token_limit=input_limit if isinstance(input_limit, int) else None,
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

    async def generate_session_notes(
        self,
        model: str,
        uploaded_file: UploadedFileInfo,
        prompt: str,
    ) -> str:
        """Generate structured Markdown notes from an active Gemini file and prompt.

        Args:
            model: Gemini model identifier (for example ``"gemini-2.5-pro"``).
            uploaded_file: Active remote file returned by ``wait_until_active``.
            prompt: Rendered prompt text including party roster details.

        Returns:
            Generated Markdown text.

        Raises:
            GeminiServiceError: If generation fails or returns empty text.
        """
        target_model = _normalize_model_id(model.strip())
        if not target_model:
            raise GeminiServiceError(
                "No Gemini model selected.",
                user_message="Please select a Gemini model in Settings before running.",
            )

        file_arg = (
            uploaded_file.raw_file
            if uploaded_file.raw_file is not None
            else uploaded_file.name
        )
        try:
            response = await asyncio.to_thread(
                lambda: self._client.models.generate_content(
                    model=target_model,
                    contents=[file_arg, prompt],
                )
            )
        except Exception as exc:
            raise self._map_error(exc, f"Generating notes with '{target_model}'") from exc

        text = str(getattr(response, "text", "") or "").strip()
        if not text:
            raise GeminiServiceError(
                f"Model '{target_model}' returned an empty response.",
                user_message="Gemini returned an empty response for this audio file.",
            )
        return text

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
