"""Shared pytest fixtures for DnD Scribe unit tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from src.core.config_manager import PartyMember


@pytest.fixture(autouse=True)
def isolate_platform_cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect platformdirs cache dir to tmp_path so tests never touch user cache."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(
        "platformdirs.user_cache_dir",
        lambda *_args, **_kwargs: str(cache_dir),
    )
    return cache_dir


@pytest.fixture
def tmp_config_dir(tmp_path: Path) -> Path:
    """Provide an isolated temporary configuration directory."""
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir


@pytest.fixture
def sample_members() -> list[PartyMember]:
    """Return a sample D&D party roster including a Dungeon Master."""
    return [
        PartyMember(player_name="Gianluca", character_name="", is_dm=True),
        PartyMember(player_name="Denis", character_name="Resner", is_dm=False),
        PartyMember(player_name="Zac", character_name="Speranza", is_dm=False),
    ]


@pytest.fixture
def sample_audio_file(tmp_path: Path) -> Path:
    """Create a dummy audio file for unit tests (no real ffmpeg invocation)."""
    audio_dir = tmp_path / "sessions"
    audio_dir.mkdir(parents=True, exist_ok=True)
    audio_file = audio_dir / "session_01.m4a"
    audio_file.write_bytes(b"FAKE_M4A_BYTES")
    return audio_file


@pytest.fixture
def mock_genai_client() -> MagicMock:
    """Provide a mocked google-genai Client object."""
    client = MagicMock()
    client.models.list.return_value = [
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
    uploaded = SimpleNamespace(
        name="files/abc123",
        state=SimpleNamespace(name="PROCESSING"),
        mime_type="audio/mp3",
    )
    active = SimpleNamespace(
        name="files/abc123",
        state=SimpleNamespace(name="ACTIVE"),
        mime_type="audio/mp3",
    )
    client.files.upload.return_value = uploaded
    client.files.get.return_value = active
    client.models.generate_content.return_value = SimpleNamespace(
        text="# Session 1 Notes\n\nThe party entered the tavern."
    )
    return client
