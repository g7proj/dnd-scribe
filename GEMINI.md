# DnD Scribe — AI Assistant & Architecture Instructions

## Project Overview

**DnD Scribe** is an open-source, cross-platform (Windows and macOS) desktop application built with Python and **pywebview** (native WebView2/WebKit shell + offline HTML/CSS/JS UI). It automates the transcription, speaker diarization, and structured summarization of long Dungeons & Dragons (and general TTRPG) session recordings using the Google Gemini API and a bundled `ffmpeg` binary (`imageio-ffmpeg`), producing clean, portable Markdown (`*_notes.md`) session notes.

---

## Mandatory Rules for AI Coding Assistants

Every AI agent operating in this repository MUST strictly adhere to the following five rules:

### 1. English Codebase & UI Localization Policy
- All source code, symbol names, technical logs, error messages, Google-style docstrings, inline comments, commit messages, repository documentation, and the default UI locale (`src/ui/web/locales/en.json`) MUST be written in clear, idiomatic **English**.
- Translated offline UI locale bundles under `src/ui/web/locales/` (for example, `it.json`) are permitted.
- Note: End users may also supply audio recordings or select an **Output Language** (including *Auto*), or customize their own system prompt in any language.

### 2. Strict Separation Between `src/core/` and `src/ui/`
- **`src/core/`** owns all business logic and external integrations: configuration management (`platformdirs` + Pydantic), default/chunk/synthesis prompt templates, audio transcoding & silence-aligned splitting (`imageio-ffmpeg`), Gemini API client (`google-genai`), pre-flight token/context estimation, OS file/folder helpers, and the async batch/single-file processing pipeline.
- **`src/ui/`** owns desktop windowing (`pywebview`), the thread-safe JS-Python `DesktopBridge`, and offline static web assets (`src/ui/web/`).
- **NEVER** import or call `google.genai`, `imageio_ffmpeg`, or `subprocess` inside `src/ui/`, and **NEVER** import `webview` inside `src/core/`. UI components must communicate with `src/core/` through typed interfaces, background async tasks, and progress/status events.

### 3. Type Hints, Validation, Security & Error Handling
- Follow **PEP 8** formatting and enforce strict Python `typing` annotations across all modules (compatible with `mypy --strict`).
- Use **Pydantic v2** (`BaseModel`) for configuration schemas, party rosters, campaign presets, pre-flight reports, and pipeline data transfer objects.
- Write concise **Google-style docstrings** for every public module, class, function, and method.
- **API Key Security**: Never hardcode, commit, or log `GEMINI_API_KEY`. Persist settings locally via `platformdirs.user_config_dir("dnd-scribe")` with restrictive file permissions where supported, and mask API keys in all UI inputs and diagnostic logs.
- **Graceful Error Handling & Cleanup**: Catch and map Gemini API quota/rate-limit (`429` / `RESOURCE_EXHAUSTED`), authentication, network, and `ffmpeg` conversion errors to clear, actionable UI states. Always clean up temporary `.mp3` files and remote Gemini Files API uploads inside `finally` blocks.

### 4. Mandatory Documentation Synchronization
- **Always update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`** whenever features, configuration schemas, dependencies, CLI/build instructions, or project files are added, modified, or removed.
- Documentation updates are part of the definition of done for every task—never defer them.

### 5. Git Branching & Pull Request Workflow (Protected `main`)
- **Never commit, push, or force-push directly to `main`**, and never rewrite history on `main`.
- Always create a dedicated branch off an up-to-date `main` using a descriptive prefix (`feat/<slug>`, `fix/<slug>`, `docs/<slug>`, `refactor/<slug>`, `test/<slug>`, `ci/<slug>`, or `chore/<slug>`).
- Keep each branch and Pull Request focused on a single cohesive change and write concise English **Conventional Commit** messages (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`, `chore:`).
- Run `pytest -v`, `ruff check .`, and `mypy src` locally before pushing; then push the branch and open a Pull Request targeting `main` with a clear English summary and verification results, waiting for required GitHub Actions CI checks (`ubuntu-latest`, `windows-latest`, `macos-15`) to pass before merging.
- Never bypass branch protection unless explicitly instructed by the maintainer.
- Create release tags (`vX.Y.Z`) only from verified commits on `main` with synchronized version metadata (`pyproject.toml`, `src/__init__.py`, `CHANGELOG.md`), and never overwrite already published release tags.

---

## Directory Structure

```text
dnd-scribe/
├── .agent/
│   └── rules/
│       └── project-standards.md   # Always-on Antigravity workspace rules
├── docs/
│   ├── ARCHITECTURE.md            # Technical architecture, pipeline, and schemas
│   └── USAGE.md                   # End-user guide & session workflow
├── src/
│   ├── __init__.py
│   ├── main.py                    # Desktop application entrypoint
│   ├── core/                      # Pure business logic & integrations (no webview imports)
│   │   ├── __init__.py
│   │   ├── audio_converter.py     # imageio-ffmpeg mono MP3 & silence-aligned splitting
│   │   ├── config_manager.py      # Pydantic models & platformdirs persistence
│   │   ├── exceptions.py          # Typed domain & API error hierarchy
│   │   ├── gemini_client.py       # google-genai model discovery, Files API, generation
│   │   ├── os_utils.py            # Cross-platform open file / reveal folder helpers
│   │   ├── pipeline.py            # Async single-file, chunked, & batch orchestration
│   │   ├── preflight.py           # Pre-flight queue & live Gemini API token checks
│   │   └── prompts.py             # Prompt templates, {party_info} & {output_language}
│   └── ui/                        # pywebview desktop UI (no google.genai/imageio_ffmpeg)
│       ├── __init__.py
│       ├── app.py                 # pywebview window launcher
│       ├── bridge.py              # Thread-safe Python <-> JS DesktopBridge
│       └── web/
│           ├── index.html         # Single-page Obsidian Studio UI markup
│           ├── styles.css         # Offline dark-slate & warm-gold styling
│           └── app.js             # State management, pre-flight queue & Markdown preview
├── tests/                         # Pytest suite (mocked Gemini API & ffmpeg)
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_audio_converter.py
│   ├── test_config_manager.py
│   ├── test_gemini_client.py
│   ├── test_pipeline.py
│   ├── test_preflight.py
│   ├── test_prompts.py
│   └── test_ui_bridge.py
├── .gitignore
├── CONTRIBUTING.md
├── GEMINI.md                      # Root AI assistant instructions (this file)
├── LICENSE
├── pyproject.toml
├── README.md
└── requirements.txt
```

---

## Development & Verification Commands

Run all quality checks before finalizing any code change:

```bash
# Run unit tests (with mocked Gemini API and ffmpeg)
pytest -v

# Lint and check formatting
ruff check .

# Strict static type checking
mypy src
```
