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
from src.core.gemini_client import (
    GeminiClient,
    ModelInfo,
    TokenUsage,
    UploadedFileInfo,
    filter_transcription_models,
    is_preview_or_dated_model,
    parse_gemini_version,
)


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


async def test_get_model_info_returns_token_limits(
    mock_genai_client: MagicMock,
) -> None:
    """get_model_info should query Google Gemini API for input/output token limits."""
    mock_genai_client.models.get.return_value = SimpleNamespace(
        name="models/gemini-4-hydrogen",
        display_name="Gemini 4 Hydrogen",
        description="Flagship reasoning model",
        input_token_limit=1_048_576,
        output_token_limit=65_536,
    )
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    info = await client.get_model_info("gemini-4-hydrogen")

    assert info is not None
    assert info.id == "gemini-4-hydrogen"
    assert info.input_token_limit == 1_048_576
    assert info.output_token_limit == 65_536
    assert await client.get_model_info("   ") is None


def test_parse_gemini_version() -> None:
    """Version parser should extract major/minor versions for Gemini models only."""
    assert parse_gemini_version("gemini-4-hydrogen") == (4, 0)
    assert parse_gemini_version("gemini-4.5-pro") == (4, 5)
    assert parse_gemini_version("gemini-2.5-pro") == (2, 5)
    assert parse_gemini_version("nano-banana-pro-preview") is None
    assert parse_gemini_version("gemma-3-27b-it") is None


def test_is_preview_or_dated_model() -> None:
    """Preview, experimental, dated, and pinned revision IDs should be detected."""
    assert is_preview_or_dated_model("gemini-4-hydrogen") is False
    assert is_preview_or_dated_model("gemini-4-neon") is False
    assert is_preview_or_dated_model("gemini-4.5-pro") is False

    assert is_preview_or_dated_model("gemini-4-hydrogen-preview") is True
    assert is_preview_or_dated_model("gemini-4-hydrogen-001") is True
    assert is_preview_or_dated_model("gemini-4-hydrogen-05-2026") is True
    assert is_preview_or_dated_model("gemini-4-exp") is True


def test_filter_transcription_models_defaults_to_stable_gemini_4_plus() -> None:
    """Default filter should keep only stable, transcription-capable Gemini 4+ models."""
    candidates = [
        ModelInfo(
            id="nano-banana-pro-preview",
            name="models/nano-banana-pro-preview",
            display_name="Nano Banana Pro Preview",
            input_token_limit=32000,
        ),
        ModelInfo(
            id="gemma-3-27b-it",
            name="models/gemma-3-27b-it",
            display_name="Gemma 3 27B",
            input_token_limit=128000,
        ),
        ModelInfo(
            id="gemini-2.5-pro",
            name="models/gemini-2.5-pro",
            display_name="Gemini 2.5 Pro",
            input_token_limit=2000000,
        ),
        ModelInfo(
            id="gemini-3-pro",
            name="models/gemini-3-pro",
            display_name="Gemini 3 Pro",
            input_token_limit=2000000,
        ),
        ModelInfo(
            id="gemini-4-image",
            name="models/gemini-4-image",
            display_name="Gemini 4 Image",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-tts",
            name="models/gemini-4-tts",
            display_name="Gemini 4 TTS",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-native-audio",
            name="models/gemini-4-native-audio",
            display_name="Gemini 4 Native Audio",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-tiny",
            name="models/gemini-4-tiny",
            display_name="Gemini 4 Tiny",
            input_token_limit=32000,
        ),
        ModelInfo(
            id="gemini-4-old",
            name="models/gemini-4-old",
            display_name="Gemini 4 Old",
            description="This model is deprecated.",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-hydrogen-preview",
            name="models/gemini-4-hydrogen-preview",
            display_name="Gemini 4 Hydrogen Preview",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-hydrogen-001",
            name="models/gemini-4-hydrogen-001",
            display_name="Gemini 4 Hydrogen 001",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4-hydrogen",
            name="models/gemini-4-hydrogen",
            display_name="Gemini 4 Hydrogen",
            input_token_limit=1000000,
        ),
        ModelInfo(
            id="gemini-4.5-pro",
            name="models/gemini-4.5-pro",
            display_name="Gemini 4.5 Pro",
            input_token_limit=2000000,
        ),
    ]

    stable_only = filter_transcription_models(candidates)
    assert [m.id for m in stable_only] == ["gemini-4.5-pro", "gemini-4-hydrogen"]

    with_preview = filter_transcription_models(candidates, include_preview_and_dated=True)
    assert [m.id for m in with_preview] == [
        "gemini-4.5-pro",
        "gemini-4-hydrogen",
        "gemini-4-hydrogen-001",
        "gemini-4-hydrogen-preview",
        "gemini-4-old",
    ]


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

    notes_result = await client.generate_session_notes("gemini-2.5-pro", ready, "Summarize")
    assert "Session 1 Notes" in notes_result.text
    assert notes_result.usage == TokenUsage()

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

    mock_genai_client.models.generate_content.side_effect = FakeHttpError(
        503,
        "UNAVAILABLE",
        "This model is currently experiencing high demand.",
    )
    with pytest.raises(GeminiServiceError) as srv_exc:
        await client.generate_session_notes(
            "gemini-4-hydrogen",
            UploadedFileInfo(name="files/1", state="ACTIVE"),
            "Prompt",
        )
    assert srv_exc.value.is_transient is True
    assert srv_exc.value.status_code == 503
    assert "503 UNAVAILABLE" in srv_exc.value.user_message
    assert "{'error'" not in srv_exc.value.user_message

    mock_genai_client.models.generate_content.side_effect = None
    mock_genai_client.models.generate_content.return_value = SimpleNamespace(text="   ")
    with pytest.raises(GeminiServiceError, match="empty response"):
        await client.generate_session_notes(
            "gemini-4-hydrogen",
            UploadedFileInfo(name="files/1", state="ACTIVE"),
            "Prompt",
        )

    mock_genai_client.models.generate_content.return_value = SimpleNamespace(
        text="## 1. Structured Session Summary\n- Unified.",
        usage_metadata=SimpleNamespace(
            prompt_token_count=1200,
            candidates_token_count=300,
            thoughts_token_count=150,
            cached_content_token_count=400,
            total_token_count=1650,
        ),
    )
    merged = await client.generate_text("gemini-4-hydrogen", "Merge summaries")
    assert "Unified." in merged.text
    assert merged.usage.prompt_tokens == 1200
    assert merged.usage.candidates_tokens == 300
    assert merged.usage.thoughts_tokens == 150
    assert merged.usage.cached_tokens == 400
    assert merged.usage.total_tokens == 1650
    assert "cached=400" in merged.usage.format_summary()

    combined = merged.usage + TokenUsage(
        prompt_tokens=100,
        candidates_tokens=50,
        thoughts_tokens=0,
        cached_tokens=0,
        total_tokens=150,
    )
    assert combined.prompt_tokens == 1300
    assert combined.total_tokens == 1800


async def test_delete_file_swallows_cleanup_errors(mock_genai_client: MagicMock) -> None:
    """Best-effort delete_file should warn and not crash cleanup."""
    mock_genai_client.files.delete.side_effect = RuntimeError("Network hiccup")
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    await client.delete_file("files/abc123")


async def test_thinking_budget_and_400_fallback_cascade(mock_genai_client: MagicMock) -> None:
    """thinking_mode='off' tries budget=0 then falls back on 400 thinking errors."""
    seen_budgets: list[int | None] = []
    seen_levels: list[str | None] = []

    class ThinkingRejectedError(Exception):
        code = 400
        status = "INVALID_ARGUMENT"

    def fake_generate(*, model: str, contents: object, **kwargs: object) -> SimpleNamespace:
        del model, contents
        cfg = kwargs.get("config")
        tc = getattr(cfg, "thinking_config", None)
        if tc is None:
            seen_budgets.append(None)
            seen_levels.append(None)
            return SimpleNamespace(text="Fallback default success.")

        budget = getattr(tc, "thinking_budget", None)
        level = getattr(tc, "thinking_level", None)
        seen_budgets.append(budget)
        seen_levels.append(str(level) if level is not None else None)
        if budget == 0:
            raise ThinkingRejectedError("thinking_budget=0 is not supported on this model")
        if level is not None and "MINIMAL" in str(level):
            raise ThinkingRejectedError("MINIMAL thinking_level is not supported")
        return SimpleNamespace(text="Fallback LOW success.")

    mock_genai_client.models.generate_content.side_effect = fake_generate
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    res = await client.generate_text("gemini-4-hydrogen", "Prompt", thinking_mode="off")

    assert res.text == "Fallback LOW success."
    assert seen_budgets[0] == 0
    assert any(lvl and "MINIMAL" in lvl for lvl in seen_levels)
    assert any(lvl and "LOW" in lvl for lvl in seen_levels)


async def test_empty_response_diagnostics_and_thinking_fallback(
    mock_genai_client: MagicMock,
) -> None:
    """Empty responses should fall back across thinking modes or surface exact reasons."""
    client = GeminiClient("test-key-123", client_factory=lambda _: mock_genai_client)
    uploaded = UploadedFileInfo(name="files/audio1", state="ACTIVE")

    # 1. HTTP 200 empty response with finish_reason=STOP on budget=0 -> falls back to MINIMAL
    seen_calls: list[str] = []

    def empty_then_ok(*, model: str, contents: object, **kwargs: object) -> SimpleNamespace:
        del model, contents
        cfg = kwargs.get("config")
        tc = getattr(cfg, "thinking_config", None)
        if getattr(tc, "thinking_budget", None) == 0:
            seen_calls.append("budget=0")
            return SimpleNamespace(
                text="",
                candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="STOP"))],
            )
        seen_calls.append("fallback")
        return SimpleNamespace(text="**[Denis / Resner]:** Recovered after empty budget=0.")

    mock_genai_client.models.generate_content.side_effect = empty_then_ok
    result = await client.generate_session_notes(
        "gemini-4-helium",
        uploaded,
        "Transcribe",
        thinking_mode="off",
    )
    assert seen_calls == ["budget=0", "fallback"]
    assert "Recovered after empty budget=0." in result.text

    # 2. finish_reason=RECITATION -> fails immediately with NO fallback retries
    call_count = 0

    def recitation_block(*, model: str, contents: object, **kwargs: object) -> SimpleNamespace:
        nonlocal call_count
        del model, contents, kwargs
        call_count += 1
        return SimpleNamespace(
            text=None,
            candidates=[SimpleNamespace(finish_reason=SimpleNamespace(name="RECITATION"))],
        )

    mock_genai_client.models.generate_content.side_effect = recitation_block
    with pytest.raises(GeminiServiceError) as rec_exc:
        await client.generate_session_notes(
            "gemini-4-helium",
            uploaded,
            "Transcribe",
            thinking_mode="off",
        )
    assert call_count == 1
    assert "RECITATION" in rec_exc.value.user_message
    assert "copyright/recitation" in rec_exc.value.user_message

    # 3. prompt_feedback.block_reason=SAFETY -> surfaces SAFETY immediately
    mock_genai_client.models.generate_content.side_effect = None
    mock_genai_client.models.generate_content.return_value = SimpleNamespace(
        text=None,
        candidates=[],
        prompt_feedback=SimpleNamespace(
            block_reason=SimpleNamespace(name="SAFETY"),
            block_reason_message="Audio triggered safety policy",
        ),
    )
    with pytest.raises(GeminiServiceError) as safety_exc:
        await client.generate_session_notes(
            "gemini-4-helium",
            uploaded,
            "Transcribe",
            thinking_mode="off",
        )
    assert "SAFETY" in safety_exc.value.user_message
    assert "Audio triggered safety policy" in safety_exc.value.user_message

    # 4. All candidates return empty text with MAX_TOKENS + usage_metadata
    mock_genai_client.models.generate_content.return_value = SimpleNamespace(
        text="",
        candidates=[
            SimpleNamespace(
                finish_reason=SimpleNamespace(name="MAX_TOKENS"),
                content=SimpleNamespace(parts=[SimpleNamespace(thought=True, text="thinking...")]),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=1000,
            candidates_token_count=0,
            thoughts_token_count=500,
            total_token_count=1500,
        ),
    )
    with pytest.raises(GeminiServiceError) as max_exc:
        await client.generate_session_notes(
            "gemini-4-helium",
            uploaded,
            "Transcribe",
            thinking_mode="off",
        )
    assert "finish_reason=MAX_TOKENS" in max_exc.value.user_message
    assert "1,500" in max_exc.value.user_message
    assert "thought parts" in max_exc.value.user_message
