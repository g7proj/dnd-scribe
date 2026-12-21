"""Embedded audio normalization and silence-aware chunking via imageio-ffmpeg."""

from __future__ import annotations

import asyncio
import contextlib
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import imageio_ffmpeg
from pydantic import BaseModel

from src.core.exceptions import AudioConversionError

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".aac", ".m4a", ".wav", ".mp3", ".ogg"}
)
DEFAULT_AUDIO_BITRATE: str = "64k"
MIN_TAIL_CHUNK_SECONDS: float = 180.0
CONSERVATIVE_SILENCE_REMOVE_FILTER: str = (
    "silenceremove=stop_periods=-1:stop_duration=2.5:"
    "stop_threshold=-42dB:stop_silence=0.75:detection=rms"
)

_DURATION_PATTERN = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_SILENCE_START_PATTERN = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_END_PATTERN = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)")


class AudioChunk(BaseModel):
    """Represents a single audio slice produced from a long session recording."""

    index: int
    total_chunks: int
    path: Path
    start_seconds: float
    content_start_seconds: float
    end_seconds: float


def is_supported_audio_file(path: Path) -> bool:
    """Return ``True`` when ``path`` has a supported audio file extension.

    Args:
        path: Candidate file path.

    Returns:
        Whether the lowercase suffix is in ``SUPPORTED_AUDIO_EXTENSIONS``.
    """
    return path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


def format_timestamp(seconds: float) -> str:
    """Format a non-negative duration in seconds as ``MM:SS`` or ``HH:MM:SS``.

    Args:
        seconds: Offset or duration in seconds.

    Returns:
        Human-readable timestamp string.
    """
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_ffmpeg_duration(stderr_text: str) -> float | None:
    """Extract total duration in seconds from ``ffmpeg`` stderr output.

    Args:
        stderr_text: Captured stderr output from ``ffmpeg -i``.

    Returns:
        Duration in seconds, or ``None`` when no duration header was found.
    """
    match = _DURATION_PATTERN.search(stderr_text)
    if not match:
        return None
    hours = int(match.group(1))
    minutes = int(match.group(2))
    secs = float(match.group(3))
    return hours * 3600.0 + minutes * 60.0 + secs


def parse_silence_intervals(stderr_text: str) -> list[tuple[float, float]]:
    """Parse ``(start, end)`` silence intervals from ``ffmpeg silencedetect`` output.

    Args:
        stderr_text: Captured stderr output from an ``ffmpeg`` ``silencedetect`` pass.

    Returns:
        List of ``(start_seconds, end_seconds)`` intervals relative to the scanned clip.
    """
    starts = [float(m.group(1)) for m in _SILENCE_START_PATTERN.finditer(stderr_text)]
    ends = [float(m.group(1)) for m in _SILENCE_END_PATTERN.finditer(stderr_text)]
    intervals: list[tuple[float, float]] = []
    for start, end in zip(starts, ends, strict=False):
        if end >= start:
            intervals.append((start, end))
    return intervals


def choose_best_cut_point(
    target_seconds: float,
    silence_intervals: Sequence[tuple[float, float]],
    window_offset_seconds: float,
) -> float:
    """Select the cleanest silence midpoint near ``target_seconds``.

    Args:
        target_seconds: Ideal nominal split timestamp in seconds.
        silence_intervals: Silence intervals relative to ``window_offset_seconds``.
        window_offset_seconds: Start offset of the scanned window in the full file.

    Returns:
        Absolute cut timestamp in seconds (falls back to ``target_seconds`` if none).
    """
    if not silence_intervals:
        return target_seconds

    best_midpoint = target_seconds
    best_score: tuple[float, float] | None = None

    for start, end in silence_intervals:
        duration = end - start
        abs_midpoint = window_offset_seconds + (start + end) / 2.0
        distance = abs(abs_midpoint - target_seconds)
        score = (round(duration, 2), -distance)
        if best_score is None or score > best_score:
            best_score = score
            best_midpoint = abs_midpoint

    return best_midpoint


def _windows_creationflags() -> int:
    """Return ``CREATE_NO_WINDOW`` on Windows to prevent console flashes in GUI builds."""
    if sys.platform.startswith("win"):
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0


class AudioConverter:
    """Converts session recordings to mono 64 kbps MP3 and slices long audio cleanly."""

    def get_ffmpeg_executable(self) -> str:
        """Locate the bundled ``ffmpeg`` executable provided by ``imageio-ffmpeg``.

        Returns:
            Absolute path or command string for the bundled ``ffmpeg`` binary.

        Raises:
            AudioConversionError: If the binary cannot be located.
        """
        try:
            exe_path = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as exc:
            raise AudioConversionError(
                f"Could not locate bundled ffmpeg binary: {exc}",
                user_message=(
                    "Bundled ffmpeg binary could not be initialized. "
                    "Please reinstall imageio-ffmpeg."
                ),
            ) from exc

        if not exe_path:
            raise AudioConversionError(
                "imageio-ffmpeg returned an empty executable path.",
                user_message="Bundled ffmpeg binary path is unavailable.",
            )
        return str(exe_path)

    async def _run_ffmpeg(self, args: Sequence[str]) -> tuple[int, str]:
        """Execute ``ffmpeg`` asynchronously with cancellation-safe termination."""
        ffmpeg_exe = self.get_ffmpeg_executable()
        exec_kwargs: dict[str, Any] = {
            "stdout": asyncio.subprocess.PIPE,
            "stderr": asyncio.subprocess.PIPE,
        }
        creationflags = _windows_creationflags()
        if creationflags != 0:
            exec_kwargs["creationflags"] = creationflags

        process = await asyncio.create_subprocess_exec(
            ffmpeg_exe,
            *args,
            **exec_kwargs,
        )

        try:
            _, stderr_bytes = await process.communicate()
        except asyncio.CancelledError:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(process.wait(), timeout=3.0)
            if process.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                    await process.wait()
            raise

        stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
        return (process.returncode if process.returncode is not None else -1, stderr_text)

    async def convert_to_mono_mp3(
        self,
        input_path: Path,
        output_dir: Path,
        *,
        bitrate: str = DEFAULT_AUDIO_BITRATE,
        trim_silence: bool = False,
    ) -> Path:
        """Transcode an input audio file to mono MP3 inside ``output_dir``.

        Args:
            input_path: Source audio file path.
            output_dir: Temporary directory where the converted MP3 will be written.
            bitrate: Target audio bitrate (defaults to ``"64k"``).
            trim_silence: When ``True``, applies a conservative ``silenceremove``
                filter to trim pauses longer than 2.5s while keeping 0.75s margins.

        Returns:
            Path to the converted mono MP3 file.

        Raises:
            AudioConversionError: If validation fails or ``ffmpeg`` exits with an error.
        """
        if not input_path.is_file():
            raise AudioConversionError(
                f"Audio file not found: '{input_path}'",
                user_message=f"Input audio file not found: {input_path.name}",
            )

        if not is_supported_audio_file(input_path):
            supported = ", ".join(sorted(SUPPORTED_AUDIO_EXTENSIONS))
            raise AudioConversionError(
                f"Unsupported audio format '{input_path.suffix}' for '{input_path}'.",
                user_message=(
                    f"Unsupported file format '{input_path.suffix}'. "
                    f"Supported formats: {supported}."
                ),
            )

        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / f"{input_path.stem}_converted.mp3"

        ffmpeg_args: list[str] = [
            "-y",
            "-i",
            str(input_path),
        ]
        if trim_silence:
            ffmpeg_args.extend(["-af", CONSERVATIVE_SILENCE_REMOVE_FILTER])
        ffmpeg_args.extend(
            [
                "-ac",
                "1",
                "-b:a",
                bitrate,
                "-vn",
                "-f",
                "mp3",
                str(output_path),
            ]
        )

        returncode, stderr_text = await self._run_ffmpeg(ffmpeg_args)

        if returncode != 0 or not output_path.is_file():
            last_line = stderr_text.splitlines()[-1] if stderr_text else "Unknown ffmpeg error."
            raise AudioConversionError(
                f"ffmpeg failed (exit {returncode}) for '{input_path}': {stderr_text}",
                user_message=(
                    f"Audio conversion failed for '{input_path.name}': {last_line}"
                ),
            )

        return output_path

    async def get_audio_duration(self, audio_path: Path) -> float:
        """Probe the total duration in seconds of ``audio_path`` using bundled ``ffmpeg``.

        Args:
            audio_path: Local audio file path.

        Returns:
            Audio duration in seconds.

        Raises:
            AudioConversionError: If the file cannot be read or duration is missing.
        """
        if not audio_path.is_file():
            raise AudioConversionError(
                f"Audio file not found for duration probe: '{audio_path}'",
                user_message=f"Audio file not found: {audio_path.name}",
            )

        _, stderr_text = await self._run_ffmpeg(["-hide_banner", "-i", str(audio_path)])
        duration = parse_ffmpeg_duration(stderr_text)
        if duration is None or duration <= 0:
            raise AudioConversionError(
                f"Could not determine duration for '{audio_path}': {stderr_text}",
                user_message=f"Unable to read audio duration for '{audio_path.name}'.",
            )
        return duration

    async def find_silence_cut_point(
        self,
        mp3_path: Path,
        target_seconds: float,
        *,
        search_window_seconds: float = 90.0,
        total_duration: float | None = None,
    ) -> float:
        """Locate the longest natural pause around ``target_seconds`` for a clean split.

        Args:
            mp3_path: Normalized MP3 file path.
            target_seconds: Ideal split timestamp in seconds.
            search_window_seconds: Half-width of the scan window around ``target_seconds``.
            total_duration: Optional known duration of ``mp3_path`` to clamp the window.

        Returns:
            Recommended split timestamp in seconds (falls back to ``target_seconds``).
        """
        if search_window_seconds <= 0:
            return target_seconds

        window_start = max(0.0, target_seconds - search_window_seconds)
        window_end = target_seconds + search_window_seconds
        if total_duration is not None:
            window_end = min(max(window_start, total_duration - 30.0), window_end)

        scan_duration = window_end - window_start
        if scan_duration <= 1.0:
            return target_seconds

        try:
            returncode, stderr_text = await self._run_ffmpeg(
                [
                    "-hide_banner",
                    "-ss",
                    f"{window_start:.3f}",
                    "-t",
                    f"{scan_duration:.3f}",
                    "-i",
                    str(mp3_path),
                    "-af",
                    "silencedetect=noise=-35dB:d=0.6",
                    "-f",
                    "null",
                    "-",
                ]
            )
        except AudioConversionError:
            return target_seconds

        if returncode != 0:
            return target_seconds

        intervals = parse_silence_intervals(stderr_text)
        return choose_best_cut_point(target_seconds, intervals, window_start)

    async def split_mp3_into_chunks(
        self,
        mp3_path: Path,
        output_dir: Path,
        *,
        chunk_duration_seconds: float,
        overlap_seconds: float = 60.0,
        search_window_seconds: float = 90.0,
    ) -> list[AudioChunk]:
        """Split a normalized MP3 into overlapping chunks snapped to natural pauses.

        Args:
            mp3_path: Normalized mono MP3 path.
            output_dir: Directory where slice files will be created.
            chunk_duration_seconds: Target duration per chunk in seconds.
            overlap_seconds: Lead-in overlap shared with the preceding chunk in seconds.
            search_window_seconds: Silence scan window half-width around each cut point.

        Returns:
            Ordered list of ``AudioChunk`` descriptors. Returns a single chunk referencing
            ``mp3_path`` directly when the file fits within ``chunk_duration_seconds``.
        """
        total_duration = await self.get_audio_duration(mp3_path)
        if total_duration <= chunk_duration_seconds:
            return [
                AudioChunk(
                    index=1,
                    total_chunks=1,
                    path=mp3_path,
                    start_seconds=0.0,
                    content_start_seconds=0.0,
                    end_seconds=total_duration,
                )
            ]

        boundaries: list[float] = [0.0]
        cursor = 0.0
        while total_duration - cursor > chunk_duration_seconds + MIN_TAIL_CHUNK_SECONDS:
            target = cursor + chunk_duration_seconds
            cut = await self.find_silence_cut_point(
                mp3_path,
                target,
                search_window_seconds=search_window_seconds,
                total_duration=total_duration,
            )
            if cut <= cursor + 60.0 or cut >= total_duration - 30.0:
                cut = min(target, total_duration)
            boundaries.append(cut)
            cursor = cut
        boundaries.append(total_duration)

        total_chunks = len(boundaries) - 1
        if total_chunks <= 1:
            return [
                AudioChunk(
                    index=1,
                    total_chunks=1,
                    path=mp3_path,
                    start_seconds=0.0,
                    content_start_seconds=0.0,
                    end_seconds=total_duration,
                )
            ]

        output_dir.mkdir(parents=True, exist_ok=True)
        chunks: list[AudioChunk] = []
        for idx in range(total_chunks):
            content_start = boundaries[idx]
            end_sec = boundaries[idx + 1]
            start_sec = 0.0 if idx == 0 else max(0.0, content_start - overlap_seconds)
            slice_duration = max(1.0, end_sec - start_sec)
            chunk_path = output_dir / f"{mp3_path.stem}_part_{idx + 1:02d}.mp3"

            returncode, stderr_text = await self._run_ffmpeg(
                [
                    "-y",
                    "-ss",
                    f"{start_sec:.3f}",
                    "-t",
                    f"{slice_duration:.3f}",
                    "-i",
                    str(mp3_path),
                    "-c",
                    "copy",
                    str(chunk_path),
                ]
            )
            if returncode != 0 or not chunk_path.is_file():
                returncode, stderr_text = await self._run_ffmpeg(
                    [
                        "-y",
                        "-ss",
                        f"{start_sec:.3f}",
                        "-t",
                        f"{slice_duration:.3f}",
                        "-i",
                        str(mp3_path),
                        "-ac",
                        "1",
                        "-b:a",
                        DEFAULT_AUDIO_BITRATE,
                        "-vn",
                        "-f",
                        "mp3",
                        str(chunk_path),
                    ]
                )
                if returncode != 0 or not chunk_path.is_file():
                    last_line = (
                        stderr_text.splitlines()[-1] if stderr_text else "Unknown ffmpeg error."
                    )
                    raise AudioConversionError(
                        f"Failed to slice chunk {idx + 1} of '{mp3_path}': {stderr_text}",
                        user_message=(
                            f"Failed to split audio segment {idx + 1}: {last_line}"
                        ),
                    )

            chunks.append(
                AudioChunk(
                    index=idx + 1,
                    total_chunks=total_chunks,
                    path=chunk_path,
                    start_seconds=start_sec,
                    content_start_seconds=content_start,
                    end_seconds=end_sec,
                )
            )

        return chunks
