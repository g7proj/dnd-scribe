# DnD Scribe — AI Assistant & Architecture Instructions

## Project Overview

**DnD Scribe** is an open-source, cross-platform (Windows and macOS) desktop application built with Python and **Flet**. It automates the transcription, speaker diarization, and structured summarization of long Dungeons & Dragons (and general TTRPG) session recordings using the Google Gemini API and a bundled `ffmpeg` binary (`imageio-ffmpeg`), producing clean Markdown (`*_notes.md`) files ready for **NotebookLM**.

---

## Mandatory Rules for AI Coding Assistants

Every AI agent operating in this repository MUST strictly adhere to the following four rules:

### 1. Strict English-Only Standard
- All source code, symbol names, UI labels, tooltips, log messages, error messages, Google-style docstrings, inline comments, commit messages, and documentation files MUST be written in clear, idiomatic **English**.
- Note: End users may supply audio recordings or customize their own system prompt in any language, but the codebase, default prompt template, and repository documentation are strictly English.

### 2. Strict Separation Between `src/core/` and `src/ui/`
- **`src/core/`** owns all business logic and external integrations: configuration management (`platformdirs` + Pydantic), default prompt templates, audio transcoding (`imageio-ffmpeg`), Gemini API client (`google-genai`), and the async batch/single-file processing pipeline.
- **`src/ui/`** owns Flet presentation logic only: views, reusable widgets, dialogs, themes, and user-facing event handlers.
- **NEVER** import or call `google.genai`, `imageio_ffmpeg`, `subprocess`, or blocking file/network operations inside `src/ui/` callbacks. UI components must communicate with `src/core/` through typed interfaces, async tasks, and progress/status callbacks.

### 3. Type Hints, Validation, Security & Error Handling
- Follow **PEP 8** formatting and enforce strict Python `typing` annotations across all modules (compatible with `mypy --strict`).
- Use **Pydantic v2** (`BaseModel`) for configuration schemas, party rosters, campaign presets, and pipeline data transfer objects.
- Write concise **Google-style docstrings** for every public module, class, function, and method.
- **API Key Security**: Never hardcode, commit, or log `GEMINI_API_KEY`. Persist settings locally via `platformdirs.user_config_dir("dnd-scribe")` with restrictive file permissions where supported, and mask API keys in all UI inputs and diagnostic logs.
- **Graceful Error Handling & Cleanup**: Catch and map Gemini API quota/rate-limit (`429` / `RESOURCE_EXHAUSTED`), authentication, network, and `ffmpeg` conversion errors to clear, actionable UI states. Always clean up temporary `.mp3` files and remote Gemini Files API uploads inside `finally` blocks.

### 4. Mandatory Documentation Synchronization
- **Always update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`** whenever features, configuration schemas, dependencies, CLI/build instructions, or project files are added, modified, or removed.
- Documentation updates are part of the definition of done for every task—never defer them.

---

## Planned Directory Structure

```text
dnd-scribe/
├── .agent/
│   └── rules/
│       └── project-standards.md   # Always-on Antigravity workspace rules
├── docs/
│   ├── ARCHITECTURE.md            # Technical architecture, pipeline, and schemas
│   └── USAGE.md                   # End-user guide & NotebookLM workflow
├── src/
│   ├── __init__.py
│   ├── main.py                    # Flet application entrypoint
│   ├── core/                      # Pure business logic & integrations (no Flet imports)
│   │   ├── __init__.py
│   │   ├── audio_converter.py     # imageio-ffmpeg mono 64 kbps MP3 converter
│   │   ├── config_manager.py      # Pydantic models & platformdirs persistence
│   │   ├── exceptions.py          # Typed domain & API error hierarchy
│   │   ├── gemini_client.py       # google-genai model listing, Files API, generation
│   │   ├── pipeline.py            # Async single-file & batch orchestration
│   │   └── prompts.py             # Default system prompt & {party_info} formatting
│   └── ui/                        # Flet UI views & components (no API/ffmpeg logic)
│       ├── __init__.py
│       ├── app.py                 # Main Flet application shell & state wiring
│       ├── theme.py               # Cross-platform theme tokens & colors
│       ├── components/
│       │   ├── __init__.py
│       │   ├── log_panel.py       # Real-time async progress & log viewer
│       │   └── roster_table.py    # Party roster editor & campaign preset controls
│       └── views/
│           ├── __init__.py
│           ├── main_view.py       # Primary workspace (input selection, run, logs)
│           └── settings_drawer.py # API key, model dropdown, Advanced Prompt editor
├── tests/                         # Pytest suite (mocked Gemini API & ffmpeg)
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_audio_converter.py
│   ├── test_config_manager.py
│   ├── test_gemini_client.py
│   ├── test_pipeline.py
│   └── test_prompts.py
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
pytest

# Lint and check formatting
ruff check .

# Strict static type checking
mypy src
```
