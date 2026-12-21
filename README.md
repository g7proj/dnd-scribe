# DnD Scribe

> Automated transcription, speaker diarization, and structured Markdown session notes for Dungeons & Dragons and tabletop RPGs—powered by Google Gemini.

---

## Overview

**DnD Scribe** is an open-source, cross-platform desktop application (Windows and macOS) built with **Python** and **pywebview** (native WebView2/WebKit window with an offline **"Emerald Grimoire"** UI in Dark Obsidian Emerald & Crisp Paper Light themes and instant **English / Italian** localization). It takes long tabletop RPG audio recordings, optimizes them locally into lightweight mono MP3 files using a bundled `ffmpeg` binary, uploads them to the Google Gemini Files API, and generates clean, diarized, portable Markdown (`*_notes.md`) summaries tailored to your party roster.

---

## Key Features

- **Secure Local API Key Storage:** Configure your `GEMINI_API_KEY` directly in the app and persist it locally via `platformdirs`—never hardcoded, committed, or written to logs.
- **Dynamic Gemini 4+ Model Selection & Split Phase 2 Model:** Automatically fetches available models from the Gemini API (`client.models.list()`), filters to transcription-ready **Gemini 4+** models (with an optional toggle for preview/dated releases), displays live API `input_token_limit` / `output_token_limit` figures, and optionally lets you pick a dedicated model for the text-only Phase 2 summary (`summary_model`).
- **Bilingual Offline UI (`EN | IT`) & "Emerald Grimoire" Themes:** Switch instantaneously between **English** and **Italian** (`src/ui/web/locales/en.json`, `it.json`, `i18n.js`) with automatic OS locale detection on first launch, and toggle between **Dark Obsidian Emerald** and **Crisp Paper Light** themes using locally bundled offline **Fraunces**, **Inter**, and **JetBrains Mono** variable `.woff2` fonts (`src/ui/web/fonts/`).
- **Guided Onboarding, Streamlined Sidebar & Quick Controls:** Features a 3-step onboarding card until an API key and model are configured, a clickable sidebar API Health Pill, and quick **Active Campaign** and **Output Language** switchers right in the **Transcribe** header.
- **Auto-Save Settings (`Basic` vs. `Advanced`) & Quality Presets:** Every Settings field auto-saves (immediately for toggles/selects, 400ms debounced for text/number/prompt inputs, without spamming model discovery calls). Includes 3 one-click quality presets (`Balanced`, `Economy / Free Tier`, `Maximum Quality`) plus optional desktop notifications and gentle offline Web Audio API chime alerts on completion.
- **Hero Drag & Drop & Pre-Flight Summary:** Drag and drop any supported recording (`.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`) or session folder anywhere on the window with emerald drag-over feedback, immediate loading spinner during duration probing, and automatic single-file vs. batch-folder detection (or use explicit **Browse Audio File** / **Browse Session Folder** buttons). Shows duration, part count (plus pending/skipped counts in batch mode), Paid Tier indicative USD cost estimates (`~$0.xx est.`, strictly hidden on Free Tier and kept out of `*_notes.md`), collapsible API token details, and live-refreshed **Checkpoint Resume** banners with **Resume Transcription** and one-click **Start Fresh** reset.
- **Zero-Dependency Embedded Audio Conversion, Local MP3 Cache & Default Silence Trimming:** Uses `imageio-ffmpeg` (bundled `ffmpeg`) to convert any supported audio into mono 64 kbps MP3—no system `ffmpeg` installation required. Conservative `silenceremove` (`> 2.5s` pauses with `0.75s` speech margins) is enabled by default in both standard config and the **Balanced** / **Economy** presets, and converted MP3s are cached locally (LRU, up to 10 files) under the OS cache directory so interrupted or repeated runs skip redundant transcoding.
- **Party Roster, Campaign Glossary & Offline Enrichment:** Manage your table's players, characters, Dungeon Master flag, and optional **Campaign Glossary / Canonical Names** with auto-saved working edits and named campaign presets to prevent phonetic drift across chunks. After each session, DnD Scribe suggests new NPCs/locations offline (zero API cost) as one-click `+ Term` / `Add All` chips below the notes reader.
- **2-Phase Pipeline, Thinking Budget, API Plan, Pipelining & Chunking:** Runs a dedicated 2-phase workflow (Phase 1: **Chunk Diarization Prompt** with `phase1_thinking_mode="low"` by default to balance clean diarization and low reasoning token costs, with optional `"off"` and `"default"` modes; Phase 2: **Final Summary Prompt** with configurable reasoning on the merged transcript for one unified `## 1. Structured Session Summary` + one continuous `## 2. Cleaned Diarized Transcript`). **60-minute** silence-aligned chunking (`60s` overlap) stays enabled by default on both **Free Tier** (`65s` safety cooldown) and **Paid Tier** (`0s` back-to-back execution plus background upload/polling pipelining for the next chunk with full overlap continuity) to prevent compression and hallucinations on long sessions. Both prompts support `{party_info}`, `{output_language}`, and `{campaign_glossary}` placeholders.
- **Enhanced Notes Reader & Live Progress:** Track the 5-step pulsing stepper, live **elapsed timer (`MM:SS`)**, shimmer progress bar, and collapsible **Technical Details / Activity Log** (collapsed by default, always kept in English, mouse-selectable and copyable). Review generated `*_notes.md` files (free of token or cost metadata) with **`Summary | Transcript | Full`** tabs, non-repeating **9-color speaker tags** (emerald for DM + 8 distinct player slots), extended safe Markdown rendering (lists, blockquotes, pipe tables), **in-notes search** with match navigation, **Quick Fix (Find & Replace)** with live counts and atomic saving, separate **Copy Recap** (summary only) vs. **Copy Markdown** buttons, **Regenerate Summary**, **Open File**, **Open Folder**, and **Fullscreen** (`Esc` to exit).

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

## Download Portable Releases

Prebuilt portable desktop bundles are published on the [GitHub Releases](https://github.com/g7proj/dnd-scribe/releases) page (no Python or `ffmpeg` installation required):

- **Windows (x64, portable):** Download `DnD-Scribe-vX.Y.Z-windows-x64.zip`, extract it, and run `DnD Scribe\DnD Scribe.exe`.
- **macOS (Apple Silicon / arm64, portable):** Download `DnD-Scribe-vX.Y.Z-macos-arm64.zip`, extract it, and move `DnD Scribe.app` to `Applications` (or run it directly).
- **Linux:** Run from source using the steps below.

> [!NOTE]
> Portable releases are unsigned open-source community builds. On first launch:
> - **Windows SmartScreen:** Click **More info** -> **Run anyway**. *(Portable builds include `DnD Scribe.exe.config` to allow loading `.NET` assemblies from downloaded `.zip` archives; if a locked-down system still reports `Python.Runtime.Loader.Initialize`, right-click the `.zip` -> **Properties** -> check **Unblock** before extracting.)*
> - **macOS Gatekeeper:** Right-click `DnD Scribe.app` -> **Open**, or run `xattr -cr "DnD Scribe.app"`.
>
> You can verify downloaded archive integrity against the `SHA256SUMS.txt` file attached to each release.

---

## Installation & Running from Source

### 1. Clone the Repository

```bash
git clone https://github.com/g7proj/dnd-scribe.git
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

DnD Scribe uses a versioned PyInstaller spec file ([dnd-scribe.spec](dnd-scribe.spec)) that produces portable `--onedir --windowed` bundles containing `src/ui/web/` assets (`fonts/`, `locales/`, `i18n.js`), custom platform icons (`src/ui/assets/`), `certifi` certificates, and `imageio-ffmpeg`.

### Windows (`.exe`) and macOS (`.app`)

Run on the target operating system inside your activated virtual environment:

```bash
pip install pyinstaller
pyinstaller --noconfirm --clean dnd-scribe.spec
```

- **Windows output:** `dist/DnD Scribe/DnD Scribe.exe` (plus `DnD Scribe.exe.config` with `loadFromRemoteSources enabled="true"` so `.NET Framework` / `pythonnet` can load cleanly from downloaded `.zip` archives without manual unblocking)
- **macOS output:** `dist/DnD Scribe.app` (configured with `CFBundleShortVersionString` matching `src/__init__.py`)

> [!TIP]
> Tagged releases (`v*`) automatically build, smoke-check, archive, checksum, and upload both **Windows x64** and **macOS arm64** portable `.zip` bundles as a draft GitHub Release via [`.github/workflows/release.yml`](.github/workflows/release.yml). See [Architecture Guide — Packaging](docs/ARCHITECTURE.md#7-packaging--cross-platform-distribution) for details.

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
