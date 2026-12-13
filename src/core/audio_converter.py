"""Embedded audio normalization via imageio-ffmpeg."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path

import imageio_ffmpeg

from src.core.exceptions import AudioConversionError

SUPPORTED_AUDIO_EXTENSIONS: frozenset[str] = frozenset(
    {".aac", ".m4a", ".wav", ".mp3", ".ogg"}
)
DEFAULT_AUDIO_BITRATE: str = "64k"


def is_supported_audio_file(path: Path) -> bool:
    """Return ``True`` when ``path`` has a supported audio file extension.

    Args:
        path: Candidate file path.

    Returns:
        Whether the lowercase suffix is in ``SUPPORTED_AUDIO_EXTENSIONS``.
    """
    return path.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS


class AudioConverter:
    """Converts supported session recordings into mono 64 kbps MP3 files."""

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

    async def convert_to_mono_mp3(
        self,
        input_path: Path,
        output_dir: Path,
        *,
        bitrate: str = DEFAULT_AUDIO_BITRATE,
    ) -> Path:
        """Transcode an input audio file to mono MP3 inside ``output_dir``.

        Args:
            input_path: Source audio file path.
            output_dir: Temporary directory where the converted MP3 will be written.
            bitrate: Target audio bitrate (defaults to ``"64k"``).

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
        ffmpeg_exe = self.get_ffmpeg_executable()

        process = await asyncio.create_subprocess_exec(
            ffmpeg_exe,
            "-y",
            "-i",
            str(input_path),
            "-ac",
            "1",
            "-b:a",
            bitrate,
            "-vn",
            "-f",
            "mp3",
            str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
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

        if process.returncode != 0 or not output_path.is_file():
            stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
            last_line = stderr_text.splitlines()[-1] if stderr_text else "Unknown ffmpeg error."
            raise AudioConversionError(
                f"ffmpeg failed (exit {process.returncode}) for '{input_path}': {stderr_text}",
                user_message=(
                    f"Audio conversion failed for '{input_path.name}': {last_line}"
                ),
            )

        return output_path
