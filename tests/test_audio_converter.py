"""Unit tests for the imageio-ffmpeg audio converter."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.audio_converter import AudioConverter, is_supported_audio_file
from src.core.exceptions import AudioConversionError


def test_is_supported_audio_file() -> None:
    """Only supported TTRPG audio formats should return True."""
    for ext in (".aac", ".m4a", ".wav", ".mp3", ".ogg", ".MP3", ".M4A"):
        assert is_supported_audio_file(Path(f"session{ext}")) is True
    assert is_supported_audio_file(Path("notes.md")) is False
    assert is_supported_audio_file(Path("video.mp4")) is False


async def test_convert_to_mono_mp3_invokes_ffmpeg_correctly(
    tmp_path: Path,
    sample_audio_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """AudioConverter should call ffmpeg with mono (-ac 1) and 64k bitrate."""
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: "/mock/bin/ffmpeg")

    captured_args: list[str] = []

    async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
        captured_args.extend(args)
        out_path = Path(args[-1])
        out_path.write_bytes(b"MP3_DATA")
        proc = MagicMock()
        proc.returncode = 0
        proc.communicate = AsyncMock(return_value=(b"", b""))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    converter = AudioConverter()
    out_dir = tmp_path / "out"
    result = await converter.convert_to_mono_mp3(sample_audio_file, out_dir)

    assert result == out_dir / "session_01_converted.mp3"
    assert result.is_file()
    assert captured_args[0] == "/mock/bin/ffmpeg"
    assert "-ac" in captured_args
    assert captured_args[captured_args.index("-ac") + 1] == "1"
    assert "-b:a" in captured_args
    assert captured_args[captured_args.index("-b:a") + 1] == "64k"


async def test_convert_to_mono_mp3_missing_or_unsupported(tmp_path: Path) -> None:
    """Missing files or unsupported extensions must raise AudioConversionError."""
    converter = AudioConverter()

    with pytest.raises(AudioConversionError):
        await converter.convert_to_mono_mp3(tmp_path / "missing.mp3", tmp_path)

    bad_file = tmp_path / "transcript.txt"
    bad_file.write_text("hello", encoding="utf-8")
    with pytest.raises(AudioConversionError):
        await converter.convert_to_mono_mp3(bad_file, tmp_path)


async def test_convert_to_mono_mp3_nonzero_exit_raises(
    tmp_path: Path,
    sample_audio_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-zero ffmpeg exit code must raise AudioConversionError."""
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: "/mock/bin/ffmpeg")

    async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
        proc = MagicMock()
        proc.returncode = 1
        proc.communicate = AsyncMock(return_value=(b"", b"Invalid data found"))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    converter = AudioConverter()
    with pytest.raises(AudioConversionError, match="Invalid data found"):
        await converter.convert_to_mono_mp3(sample_audio_file, tmp_path / "out")


async def test_convert_to_mono_mp3_cancellation_terminates_process(
    tmp_path: Path,
    sample_audio_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cancelling conversion should terminate the spawned ffmpeg subprocess."""
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: "/mock/bin/ffmpeg")

    proc = MagicMock()
    proc.returncode = None
    proc.terminate = MagicMock()
    proc.kill = MagicMock()
    proc.wait = AsyncMock(return_value=-15)
    proc.communicate = AsyncMock(side_effect=asyncio.CancelledError())

    async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    converter = AudioConverter()
    with pytest.raises(asyncio.CancelledError):
        await converter.convert_to_mono_mp3(sample_audio_file, tmp_path / "out")

    proc.terminate.assert_called_once()
