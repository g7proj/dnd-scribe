"""Unit tests for the Google Gemini API client wrapper."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.core.exceptions import (
    AuthenticationError,
    GeminiServiceError,
    PipelineCancelledError,
    RateLimitError,
)
from src.core.gemini_client import GeminiClient, UploadedFileInfo


def test_empty_api_key_raises_authentication_error() -> None:
    """Empty API keys must fail immediately with AuthenticationError."""
    with pytest.raises(AuthenticationError):
        GeminiClient("   ")


async def test_list_generate_content_models_filters_correctly(
    mock_genai_client: MagicMock,
) -> None:
    """Only generateContent models should be returned, with Gemini models sorted first."""
    mock_genai_client.models.list.return_value = [
        SimpleNamespace(
            name="models/gemma-3-27b-it",
            display_name="Gemma 3 27B",
            supported_generation_methods=["generateContent"],
            input_token_limit=8192,
        ),
        SimpleNamespace(
            name="models/gemini-2.5-pro",
            display_name="Gemini 2.5 Pro",
            supported_actions=["generateContent", "countTokens"],
            input_token_limit=2000000,
        ),
        SimpleNamespace(
            name="models/text-embedding-004",
            display_name="Text Embedding 004",
            supported_actions=["embedContent"],
            input_token_limit=2048,
        ),
    ]
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    models = await client.list_generate_content_models()

    assert [m.id for m in models] == ["gemini-2.5-pro", "gemma-3-27b-it"]
    assert models[0].display_name == "Gemini 2.5 Pro"


async def test_upload_poll_generate_and_delete(
    tmp_path: Path,
    mock_genai_client: MagicMock,
) -> None:
    """Upload, PROCESSING->ACTIVE polling, generation, and cleanup should succeed."""
    processing = SimpleNamespace(name="files/abc123", state=SimpleNamespace(name="PROCESSING"))
    active = SimpleNamespace(name="files/abc123", state=SimpleNamespace(name="ACTIVE"))
    mock_genai_client.files.get.side_effect = [processing, active]

    mp3 = tmp_path / "session.mp3"
    mp3.write_bytes(b"MP3")

    client = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )
    uploaded = await client.upload_audio(mp3)
    assert uploaded.name == "files/abc123"

    polled_states: list[str] = []
    ready = await client.wait_until_active(uploaded.name, on_poll=polled_states.append)
    assert polled_states == ["PROCESSING", "ACTIVE"]
    assert ready.state == "ACTIVE"

    notes = await client.generate_session_notes("gemini-2.5-pro", ready, "Summarize")
    assert "Session 1 Notes" in notes

    await client.delete_file(ready.name)
    mock_genai_client.files.delete.assert_called_once_with(name="files/abc123")


async def test_wait_until_active_failed_and_cancelled(mock_genai_client: MagicMock) -> None:
    """FAILED remote state and user cancellation must raise typed exceptions."""
    mock_genai_client.files.get.return_value = SimpleNamespace(
        name="files/bad",
        state=SimpleNamespace(name="FAILED"),
    )
    client = GeminiClient(
        "test-key-123",
        client_factory=lambda _: mock_genai_client,
        poll_interval_seconds=0.01,
    )

    with pytest.raises(GeminiServiceError, match="FAILED"):
        await client.wait_until_active("files/bad")

    cancel_event = asyncio.Event()
    cancel_event.set()
    with pytest.raises(PipelineCancelledError):
        await client.wait_until_active("files/bad", cancel_event=cancel_event)


async def test_error_mapping_and_secret_redaction(mock_genai_client: MagicMock) -> None:
    """429, 401/403, and 500 errors should map cleanly and redact the API key."""
    secret = "AIzaSySecretKeyForErrorTest"

    class FakeHttpError(Exception):
        def __init__(self, code: int, status: str, message: str) -> None:
            super().__init__(message)
            self.code = code
            self.status = status

    mock_genai_client.models.list.side_effect = FakeHttpError(
        429,
        "RESOURCE_EXHAUSTED",
        f"Quota exceeded for key {secret}",
    )
    client = GeminiClient(secret, client_factory=lambda _: mock_genai_client)
    with pytest.raises(RateLimitError) as rate_exc:
        await client.list_generate_content_models()
    assert secret not in str(rate_exc.value)

    mock_genai_client.models.list.side_effect = FakeHttpError(
        401,
        "UNAUTHENTICATED",
        f"Invalid API key {secret}",
    )
    with pytest.raises(AuthenticationError) as auth_exc:
        await client.list_generate_content_models()
    assert secret not in str(auth_exc.value)

    mock_genai_client.models.generate_content.return_value = SimpleNamespace(text="   ")
    with pytest.raises(GeminiServiceError, match="empty response"):
        await client.generate_session_notes(
            "gemini-2.5-pro",
            UploadedFileInfo(name="files/1", state="ACTIVE"),
            "Prompt",
        )


async def test_delete_file_swallows_cleanup_errors(mock_genai_client: MagicMock) -> None:
    """Best-effort delete_file should warn and not crash cleanup."""
    mock_genai_client.files.delete.side_effect = RuntimeError("Network hiccup")
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    await client.delete_file("files/abc123")
