# DnD Scribe

> Automated transcription, speaker diarization, and structured Markdown session notes for Dungeons & Dragons and tabletop RPGs—powered by Google Gemini and designed for NotebookLM.

<!--
![DnD Scribe Main Window](docs/images/main-window-placeholder.png)
![DnD Scribe Advanced Settings](docs/images/settings-drawer-placeholder.png)
-->

> [!NOTE]
> Screenshots will be added to `docs/images/` once the UI implementation is finalized.

---

## Overview

**DnD Scribe** is an open-source, cross-platform desktop application (Windows and macOS) built with **Python** and **Flet**. It takes long tabletop RPG audio recordings, optimizes them locally into lightweight mono MP3 files using a bundled `ffmpeg` binary, uploads them to the Google Gemini Files API, and generates clean, diarized, NotebookLM-ready Markdown (`*_notes.md`) summaries tailored to your party roster.

---

## Key Features

- **Secure Local API Key Storage:** Configure your `GEMINI_API_KEY` directly in the app and persist it locally via `platformdirs`—never hardcoded, committed, or written to logs.
- **Dynamic Gemini Model Selection:** Automatically fetches available models from the Gemini API (`client.models.list()`) and filters them to transcription-ready **Gemini 4+** models (excluding legacy, image, and TTS models, with an optional toggle to show preview or dated releases).
- **Single-File & Batch Folder Processing:** Transcribe a single recording (`.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`) or point DnD Scribe at a session folder to batch-process recordings, automatically skipping files that already have a generated `*_notes.md`.
- **Zero-Dependency Embedded Audio Conversion:** Uses `imageio-ffmpeg` (bundled `ffmpeg`) to convert any supported audio into mono 64 kbps MP3 inside a temporary directory before upload—no system `ffmpeg` installation required.
- **Party Roster & Campaign Presets:** Manage your table's players, characters, classes/roles, and Dungeon Master flag in an interactive roster table, with support for saving and loading campaign presets.
- **Hidden Advanced System Prompt & Free Tier Chunking:** Customize the system prompt inside a collapsible **Advanced Settings** drawer with `{party_info}` placeholder injection and **Reset to Default**, or enable **Free Tier Chunked Mode** (default **60 min** silence-aligned chunks, **60s** overlap, **65s** cooldown pacing, Map-Reduce summary synthesis, and automatic checkpoint resume).
- **Non-Blocking Async Pipeline:** Audio conversion, upload, server processing polling, content generation, and temporary/remote cleanup run asynchronously with real-time progress logs.

---

## Prerequisites

- **Python 3.10+** (when running from source)
- A **Google Gemini API key** from [Google AI Studio](https://aistudio.google.com/)
- *No external `ffmpeg` binary is required*—`imageio-ffmpeg` bundles it automatically.

---

## Installation & Running from Source

### 1. Clone the Repository

```bash
git clone https://github.com/<your-org>/dnd-scribe.git
cd dnd-scribe
```

### 2. Create a Virtual Environment & Install Dependencies

**Windows (PowerShell):**

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

For contributor/developer tools (`pytest`, `ruff`, `mypy`), install in editable mode with dev extras:

```bash
pip install -e ".[dev]"
```

### 3. Launch the Application

```bash
python -m src.main
```

*(Or, if installed via `pip install -e .`, run `dnd-scribe`.)*

---

## Building Standalone Executables

DnD Scribe uses Flet's packaging toolchain to produce standalone desktop bundles with `imageio-ffmpeg` included.

### Windows (`.exe`)

```powershell
flet build windows
# Or for a single-file desktop package:
flet pack src/main.py --name "DnD Scribe"
```

### macOS (`.app`)

```bash
flet build macos
# Or using flet pack:
flet pack src/main.py --name "DnD Scribe"
```

> [!TIP]
> Ensure you run packaging commands on the target OS (Windows for `.exe`, macOS for `.app`) inside your activated virtual environment. See [Architecture Guide — Packaging](docs/ARCHITECTURE.md#packaging--cross-platform-distribution) for details.

---

## Development & Testing

```bash
# Run unit tests (Gemini API and ffmpeg are mocked)
pytest -v

# Lint with Ruff
ruff check .

# Strict type checking with mypy
mypy src
```

---

## Documentation

- **[User Guide](docs/USAGE.md):** Step-by-step instructions for API setup, party configuration, batch processing, and importing notes into NotebookLM.
- **[Architecture Guide](docs/ARCHITECTURE.md):** Module layout, async pipeline diagram, Gemini integration notes, and configuration schemas.
- **[Contributing Guide](CONTRIBUTING.md):** Guidelines for bug reports, feature branches, code standards, and pull requests.

---

## License

This project is licensed under the **MIT License**. See [LICENSE](LICENSE) for details.
