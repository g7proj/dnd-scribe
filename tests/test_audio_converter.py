"""Unit tests for the imageio-ffmpeg audio converter."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from src.core.audio_converter import (
    CONSERVATIVE_SILENCE_REMOVE_FILTER,
    AudioConverter,
    choose_best_cut_point,
    format_timestamp,
    is_supported_audio_file,
    parse_ffmpeg_duration,
    parse_silence_intervals,
)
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
    assert "-af" not in captured_args

    captured_args.clear()
    trimmed = await converter.convert_to_mono_mp3(
        sample_audio_file,
        tmp_path / "out_trimmed",
        trim_silence=True,
    )
    assert trimmed.is_file()
    assert "-af" in captured_args
    assert captured_args[captured_args.index("-af") + 1] == CONSERVATIVE_SILENCE_REMOVE_FILTER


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


def test_ffmpeg_parsers_and_cut_point_selection() -> None:
    """Duration, silence parsing, timestamp formatting, and cut selection should be accurate."""
    stderr = (
        "Input #0, mp3, from 'session.mp3':\n"
        "  Duration: 02:15:30.50, start: 0.000000, bitrate: 64 kb/s\n"
        "[silencedetect @ 0x1] silence_start: 12.0\n"
        "[silencedetect @ 0x1] silence_end: 13.5 | silence_duration: 1.5\n"
        "[silencedetect @ 0x1] silence_start: 40.0\n"
        "[silencedetect @ 0x1] silence_end: 43.0 | silence_duration: 3.0\n"
    )
    assert parse_ffmpeg_duration(stderr) == pytest.approx(8130.5)
    assert parse_ffmpeg_duration("no duration") is None

    intervals = parse_silence_intervals(stderr)
    assert intervals == [(12.0, 13.5), (40.0, 43.0)]

    # Longest silence is (40.0, 43.0) -> midpoint 41.5 + window_offset 3510.0 = 3551.5
    assert choose_best_cut_point(3600.0, intervals, 3510.0) == pytest.approx(3551.5)
    assert choose_best_cut_point(3600.0, [], 3510.0) == pytest.approx(3600.0)

    assert format_timestamp(45) == "00:45"
    assert format_timestamp(3665) == "01:01:05"


async def test_split_mp3_into_chunks_single_and_multi(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """split_mp3_into_chunks should skip splitting short files and add 60s overlap on splits."""
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: "/mock/bin/ffmpeg")
    mp3 = tmp_path / "session.mp3"
    mp3.write_bytes(b"MP3")

    duration_str = "Duration: 00:45:00.00, bitrate: 64 kb/s"

    async def fake_exec_short(*args: str, **kwargs: object) -> MagicMock:
        proc = MagicMock()
        proc.returncode = 0
        proc.communicate = AsyncMock(return_value=(b"", duration_str.encode()))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec_short)
    converter = AudioConverter()
    short_chunks = await converter.split_mp3_into_chunks(
        mp3,
        tmp_path / "chunks_short",
        chunk_duration_seconds=3600.0,
        overlap_seconds=60.0,
    )
    assert len(short_chunks) == 1
    assert short_chunks[0].path == mp3

    # Long file: 2h 10m (7800s) -> split around 3600s on silence midpoint
    long_duration = "Duration: 02:10:00.00, bitrate: 64 kb/s"
    silence_log = (
        "[silencedetect @ 0x1] silence_start: 80.0\n"
        "[silencedetect @ 0x1] silence_end: 82.0 | silence_duration: 2.0\n"
    )
    slice_commands: list[tuple[str, ...]] = []

    async def fake_exec_long(*args: str, **kwargs: object) -> MagicMock:
        proc = MagicMock()
        proc.returncode = 0
        if "silencedetect=noise=-35dB:d=0.6" in args:
            proc.communicate = AsyncMock(return_value=(b"", silence_log.encode()))
        elif "-c" in args and "copy" in args:
            slice_commands.append(args)
            Path(args[-1]).write_bytes(b"SLICE")
            proc.communicate = AsyncMock(return_value=(b"", b""))
        else:
            proc.communicate = AsyncMock(return_value=(b"", long_duration.encode()))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec_long)
    chunks = await converter.split_mp3_into_chunks(
        mp3,
        tmp_path / "chunks_long",
        chunk_duration_seconds=3600.0,
        overlap_seconds=60.0,
        search_window_seconds=90.0,
    )

    assert len(chunks) == 3
    assert chunks[0].start_seconds == 0.0
    assert chunks[0].end_seconds == pytest.approx(3591.0)
    assert chunks[1].content_start_seconds == pytest.approx(3591.0)
    assert chunks[1].start_seconds == pytest.approx(3531.0)  # 60s overlap
    assert chunks[1].end_seconds == pytest.approx(7182.0)
    assert chunks[2].content_start_seconds == pytest.approx(7182.0)
    assert chunks[2].start_seconds == pytest.approx(7122.0)  # 60s overlap
    assert chunks[2].end_seconds == pytest.approx(7800.0)
    assert len(slice_commands) == 3


async def test_run_ffmpeg_sets_create_no_window_on_windows_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_run_ffmpeg must pass CREATE_NO_WINDOW on Windows and omit it on POSIX/macOS."""
    monkeypatch.setattr("imageio_ffmpeg.get_ffmpeg_exe", lambda: "/mock/bin/ffmpeg")

    captured_kwargs: list[dict[str, object]] = []

    async def fake_exec(*args: str, **kwargs: object) -> MagicMock:
        captured_kwargs.append(dict(kwargs))
        proc = MagicMock()
        proc.returncode = 0
        proc.communicate = AsyncMock(return_value=(b"", b""))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    converter = AudioConverter()

    monkeypatch.setattr("src.core.audio_converter.sys.platform", "win32")
    monkeypatch.setattr(
        "src.core.audio_converter.subprocess.CREATE_NO_WINDOW",
        0x08000000,
        raising=False,
    )
    await converter._run_ffmpeg(["-version"])
    assert captured_kwargs[-1].get("creationflags") == 0x08000000

    monkeypatch.setattr("src.core.audio_converter.sys.platform", "darwin")
    await converter._run_ffmpeg(["-version"])
    assert "creationflags" not in captured_kwargs[-1]
