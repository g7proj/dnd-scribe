# DnD Scribe

> Automated transcription, speaker diarization, and structured Markdown session notes for Dungeons & Dragons and tabletop RPGs—powered by Google Gemini.

<!--
![DnD Scribe Main Window](docs/images/main-window-placeholder.png)
![DnD Scribe Advanced Settings](docs/images/settings-drawer-placeholder.png)
-->

> [!NOTE]
> Screenshots will be added to `docs/images/` once the UI implementation is finalized.

---

## Overview

**DnD Scribe** is an open-source, cross-platform desktop application (Windows and macOS) built with **Python** and **pywebview** (native WebView2/WebKit window with an offline minimalist UI supporting Light and Dark themes). It takes long tabletop RPG audio recordings, optimizes them locally into lightweight mono MP3 files using a bundled `ffmpeg` binary, uploads them to the Google Gemini Files API, and generates clean, diarized, portable Markdown (`*_notes.md`) summaries tailored to your party roster.

---

## Key Features

- **Secure Local API Key Storage:** Configure your `GEMINI_API_KEY` directly in the app and persist it locally via `platformdirs`—never hardcoded, committed, or written to logs.
- **Dynamic Gemini 4+ Model Selection & Split Phase 2 Model:** Automatically fetches available models from the Gemini API (`client.models.list()`), filters to transcription-ready **Gemini 4+** models (with an optional toggle for preview/dated releases), displays live API `input_token_limit` / `output_token_limit` figures, and optionally lets you pick a dedicated model for the text-only Phase 2 summary (`summary_model`).
- **Pre-Flight Queue, Cost Estimates & Checkpoint Management:** Scans selected files or folders before starting, shows per-file durations, skip vs. overwrite status, estimated token/request counts against live Gemini API context limits, structured warning codes, indicative Paid Tier USD cost estimates (`src/core/pricing.py`, strictly hidden on Free Tier and kept out of `*_notes.md`), and saved partial chunk checkpoint inspection/discard helpers.
- **Single-File, Batch Folder & Native Drag & Drop:** Transcribe a single recording (`.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`) or batch-process a session folder (skipping existing `*_notes.md` files by default, with an optional **Overwrite existing** switch). Supports explicit Browse dialogs as well as native window Drag & Drop (`pywebview` DOM handlers) with automatic single-file vs. batch-folder detection.
- **Output Language, UI Locale Config & Quality Presets:** Choose *Auto (Match Audio Language)* or force a specific output language (English, Italian, Spanish, French, German, Portuguese) without editing the prompt. Configuration also supports persisting UI language (`en`/`it` with first-run OS locale detection), one-click quality preset profiles (`balanced`, `free_tier`, `max_quality`), and completion notification/sound preferences (UI controls will be wired in upcoming UI milestones).
- **Zero-Dependency Embedded Audio Conversion & Optional Silence Trimming:** Uses `imageio-ffmpeg` (bundled `ffmpeg`) to convert any supported audio into mono 64 kbps MP3 inside a temporary directory before upload—no system `ffmpeg` installation required. Includes an optional conservative `silenceremove` pass (`> 2.5s` pauses with `0.75s` speech margins) to reduce audio input token costs.
- **Simplified Party Roster, Campaign Glossary & Presets:** Manage your table's players, characters, Dungeon Master flag, and optional **Campaign Glossary / Canonical Names** (recurrent NPCs, deities, locations) with auto-saved working edits and named campaign presets to prevent phonetic drift across chunks. Core notes utilities (`src/core/notes_tools.py`) also support section splitting, atomic Find & Replace, and offline glossary suggestions.
- **2-Phase Pipeline, Thinking Budget, API Plan, Pipelining & Chunking:** Runs a dedicated 2-phase workflow (Phase 1: **Chunk Diarization Prompt** with `phase1_thinking_mode="low"` by default to balance clean diarization and low reasoning token costs, with optional `"off"` and `"default"` modes; Phase 2: **Final Summary Prompt** with configurable reasoning on the merged transcript for one unified `## 1. Structured Session Summary` + one continuous `## 2. Cleaned Diarized Transcript`). **60-minute** silence-aligned chunking (`60s` overlap) stays enabled by default on both **Free Tier** (`65s` safety cooldown) and **Paid Tier** (`0s` back-to-back execution plus background upload/polling pipelining for the next chunk with full overlap continuity) to prevent compression and hallucinations on long sessions. Both prompts support `{party_info}`, `{output_language}`, and `{campaign_glossary}` placeholders.
- **Live Stepper, Token Telemetry, Summary Re-Run & Light/Dark Themes:** Watch the 5-step pipeline stepper and selectable, one-click copyable **Activity Log** (including per-chunk, Phase 2, and session-total Gemini `usage_metadata` token breakdowns) in real time, switch between **Light** and **Dark** themes from the sidebar, and preview generated `*_notes.md` files in-app (keeping the saved `*_notes.md` file free of token metadata) with **Regenerate Summary** (text-only Phase 2 re-run without re-uploading audio), **Copy Markdown**, **Open File**, and **Open Folder** actions.

---

## API Key & Privacy

- **Local Key Storage:** Your `GEMINI_API_KEY` is stored only in your local user configuration directory via `platformdirs` and is never hardcoded, committed, or written to logs.
- **Free Tier vs. Paid Tier:**
  - **Free Tier:** Applies a configurable safety cooldown (default `65s`) between chunks, before the Phase 2 summary call, and between batch files to respect strict RPM/TPM limits. Under Google's Gemini API Free Tier terms, audio files and prompts sent to the API may be used by Google to train and improve its models.
  - **Paid Tier (Billing Enabled):** Runs chunks back-to-back with `0s` cooldown while retaining automatic exponential-backoff retries if an unexpected `429` or `503` occurs. According to Google's API terms, Paid Tier prompts and audio are not used to train models.
- **Why 60-Minute Chunking Stays Enabled on Paid Tier:** Keeping 60-minute silence-aligned chunking active on both plans prevents long-context compression and hallucinations, ensuring consistent diarization across multi-hour sessions.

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

DnD Scribe can be packaged into standalone Windows (`.exe`) and macOS (`.app`) bundles with **PyInstaller**, bundling `src/ui/web/` assets (including `src/ui/web/locales/` when present) and `imageio-ffmpeg`.

### Windows (`.exe`)

```powershell
pip install pyinstaller
pyinstaller --noconfirm --windowed --name "DnD Scribe" `
  --add-data "src/ui/web;src/ui/web" `
  --collect-all imageio_ffmpeg `
  src/main.py
```

### macOS (`.app`)

```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name "DnD Scribe" \
  --add-data "src/ui/web:src/ui/web" \
  --collect-all imageio_ffmpeg \
  src/main.py
```

> [!TIP]
> Ensure you run packaging commands on the target OS (Windows for `.exe`, macOS for `.app`) inside your activated virtual environment. See [Architecture Guide — Packaging](docs/ARCHITECTURE.md#7-packaging--cross-platform-distribution) for details.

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

- **[User Guide](docs/USAGE.md):** Step-by-step instructions for API setup, party configuration, batch processing, and reviewing or exporting generated Markdown notes.
- **[Architecture Guide](docs/ARCHITECTURE.md):** Module layout, async pipeline diagram, Gemini integration notes, and configuration schemas.
- **[Contributing Guide](CONTRIBUTING.md):** Guidelines for bug reports, feature branches, code standards, and pull requests.

---

## License

This project is licensed under the **MIT License**. See [LICENSE](LICENSE) for details.
