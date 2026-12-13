# DnD Scribe — Technical Architecture

> Technical breakdown of DnD Scribe's modular codebase, async processing pipeline, Gemini API integration, configuration schemas, and packaging strategy.

---

## 1. Architectural Principles

DnD Scribe enforces strict architectural boundaries to ensure maintainability, testability, and responsive desktop UX:

1. **Strict Core / UI Separation:**
   - `src/core/` contains pure Python business logic, configuration persistence, audio transcoding, Gemini API communication, and pipeline orchestration. It has **zero** imports from `flet`.
   - `src/ui/` contains Flet views, reusable components, dialogs, and theme definitions. It **never** calls `google-genai`, `imageio-ffmpeg`, `subprocess`, or blocking filesystem I/O directly inside UI event handlers.
2. **Non-Blocking Async Execution:**
   - Long-running operations (audio transcoding, file uploads, polling, and LLM inference) execute asynchronously off the UI thread and stream structured progress events back to Flet controls.
3. **Zero External OS Dependencies:**
   - Audio preprocessing relies on `imageio-ffmpeg`, which ships a prebuilt `ffmpeg` binary per platform, eliminating manual user setup on Windows and macOS.
4. **Strict Typing & Validation:**
   - All modules follow PEP 8, pass `mypy --strict`, and validate settings/presets with Pydantic v2 models.

---

## 2. Project Structure

```text
dnd-scribe/
├── .agent/
│   └── rules/
│       └── project-standards.md   # Workspace AI enforcement rules
├── docs/
│   ├── ARCHITECTURE.md            # Technical architecture (this document)
│   └── USAGE.md                   # End-user guide & NotebookLM instructions
├── src/
│   ├── __init__.py
│   ├── main.py                    # Desktop entrypoint launching the Flet app
│   ├── core/
│   │   ├── __init__.py
│   │   ├── audio_converter.py     # imageio-ffmpeg transcoding (mono 64 kbps MP3)
│   │   ├── config_manager.py      # Pydantic schemas & platformdirs persistence
│   │   ├── exceptions.py          # Domain errors (Auth, Quota, Audio, Pipeline)
│   │   ├── gemini_client.py       # google-genai wrapper (models, files, generate)
│   │   ├── pipeline.py            # Single-file & batch async processing engine
│   │   └── prompts.py             # Default prompt & {party_info} template renderer
│   └── ui/
│       ├── __init__.py
│       ├── app.py                 # Top-level Flet state & core wiring
│       ├── theme.py               # Material/desktop theme tokens
│       ├── components/
│       │   ├── __init__.py
│       │   ├── log_panel.py       # Scrollable async log stream & progress bar
│       │   └── roster_table.py    # Editable party table & preset selector
│       └── views/
│           ├── __init__.py
│           ├── main_view.py       # File/folder picker, roster, run controls, logs
│           └── settings_drawer.py # API key, model dropdown, Advanced Prompt editor
├── tests/
│   ├── __init__.py
│   ├── conftest.py                # Shared fixtures & mocks
│   ├── test_audio_converter.py
│   ├── test_config_manager.py
│   ├── test_gemini_client.py
│   ├── test_pipeline.py
│   └── test_prompts.py
├── .gitignore
├── CONTRIBUTING.md
├── GEMINI.md
├── LICENSE
├── pyproject.toml
└── requirements.txt
```

> [!NOTE]
> The legacy prototype script `main.py` at the repository root serves as the reference starting point and will be retired or archived once `src/` reaches feature parity.

---

## 3. Async Processing Pipeline

Each session recording flows through an isolated, resource-safe pipeline with guaranteed cleanup in `finally` blocks:

```mermaid
flowchart TD
    A["Input Selection (Single File or Batch Folder)"] --> B{"Output *_notes.md Exists?"}
    B -- "Yes (Batch Mode)" --> C["Skip File & Emit Log Event"]
    B -- "No" --> D["Convert to Mono 64 kbps MP3 in Temp Dir (imageio-ffmpeg)"]
    D --> E["Upload Temp MP3 to Gemini Files API"]
    E --> F{"Poll File State (PROCESSING -> ACTIVE)"}
    F -- "PROCESSING" --> F
    F -- "FAILED / Timeout" --> G["Raise Pipeline Error & Surface to UI"]
    F -- "ACTIVE" --> H["Call generate_content with Formatted Prompt"]
    H --> I["Write <stem>_notes.md Alongside Source Audio"]
    I --> J["Finally: Delete Remote Gemini File & Remove Temp MP3"]
    G --> J
```

### Long Audio Chunking (Free Tier Mode)
When `ChunkingConfig.enabled` is `True` and the normalized MP3 exceeds `chunk_duration_minutes` (default `60` min):
1. **Silence-Aligned Splitting:** `AudioConverter.split_mp3_into_chunks()` runs `ffmpeg silencedetect` within `±90s` of each target boundary and slices via stream copy (`-c copy`), adding `overlap_seconds` (`60s` default) lead-in to parts `2..N`.
2. **Conditional Continuity Hand-off:** `render_chunk_prompt()` passes a rolling summary plus the trailing lines of Part `N-1`, instructing Gemini to skip lines already transcribed while safely ignoring off-topic table chatter in the overlap window.
3. **Cooldown Pacing, Retries & Checkpoints:** `TranscriptionPipeline` waits `request_delay_seconds` (`65s` default) between API calls, retries transient per-minute `429` errors, and saves each completed `ChunkCheckpointEntry` under `platformdirs.user_cache_dir("dnd-scribe", appauthor=False)/checkpoints/` so daily RPD limits or interruptions resume cleanly.
4. **Map-Reduce Synthesis:** After all chunks complete, `GeminiClient.generate_text()` merges per-chunk summaries into one unified `Structured Session Summary`, and the cleaned transcripts are stitched in chronological order before deleting the checkpoint.

### Key Pipeline Guarantees
- **Supported Extensions:** `.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg` (case-insensitive).
- **Audio Normalization:** Always transcodes to mono (`-ac 1`), 64 kbps (`-b:a 64k`) MP3 in a unique temporary directory via `tempfile.TemporaryDirectory` so source audio files are never mutated.
- **Deterministic Skip Logic:** In batch folder mode, `<source_stem>_notes.md` is checked in the same directory as the audio file before any conversion or upload begins.
- **Guaranteed Cleanup:** Both the temporary local MP3 and the uploaded Gemini File object are cleaned up inside `finally` blocks—even on cancellation or API failure.

---

## 4. Gemini API Integration (`google-genai`)

`src/core/gemini_client.py` encapsulates all `google.genai` SDK calls:

- **Dynamic Model Discovery & Smart Filtering:** `GeminiClient.list_generate_content_models()` materializes the `client.models.list()` pager off the event loop via `asyncio.to_thread` and filters models supporting `"generateContent"` (checking `supported_actions` with `supported_generation_methods` fallback). `filter_transcription_models()` then applies `parse_gemini_version()` and `is_preview_or_dated_model()` to retain only **Gemini 4+** models with at least `100,000` input tokens, excluding image/TTS/live-audio/robotics/embedding modalities, sorting newest versions first, and hiding preview/experimental/dated/deprecated builds unless the user enables **Show preview & dated models**.
- **Files API Upload & Polling:** `GeminiClient.upload_audio()` uploads the temporary MP3 via `asyncio.to_thread`, and `GeminiClient.wait_until_active()` polls `client.files.get(name=...)` while state is `PROCESSING`, supporting `asyncio.Event` cancellation (`PipelineCancelledError`).
- **Error Mapping:** Translates SDK and HTTP errors into typed domain exceptions (`src/core/exceptions.py`):
  - Quota / Rate-limit errors (`429` / `RESOURCE_EXHAUSTED`) -> `RateLimitError`
  - Authentication / invalid key errors (`401` / `403`) -> `AuthenticationError`
  - Transient network or server errors (`5xx`) -> `GeminiServiceError`

---

## 5. Configuration & Persistence Schema

Configuration is modeled with **Pydantic v2** in `src/core/config_manager.py` and persisted atomically as `config.json` in `platformdirs.user_config_dir("dnd-scribe", appauthor=False)`:

- **Windows:** `%LOCALAPPDATA%\dnd-scribe\config.json`
- **macOS:** `~/Library/Application Support/dnd-scribe/config.json`

### Core Data Models

| Model | Fields | Purpose |
| :--- | :--- | :--- |
| `PartyMember` | `player_name: str`, `character_name: str`, `role_or_class: str`, `is_dm: bool` | Represents one participant at the table. |
| `CampaignPreset` | `name: str`, `members: list[PartyMember]` | Named party roster preset for quick campaign switching. |
| `ChunkingConfig` | `enabled: bool`, `chunk_duration_minutes: int`, `overlap_seconds: int`, `request_delay_seconds: int`, `max_rate_limit_retries: int`, `silence_search_window_seconds: int` | Long-audio splitting and Free Tier rate-limit pacing parameters. |
| `AppConfig` | `api_key: str`, `selected_model: str`, `show_preview_models: bool`, `system_prompt: str`, `active_preset: str \| None`, `presets: list[CampaignPreset]`, `last_input_dir: str \| None`, `enable_chunking: bool`, `chunk_duration_minutes: int`, `chunk_overlap_seconds: int`, `request_delay_seconds: int` | Persisted application settings and presets. |

### Security & Secret Handling
- `GEMINI_API_KEY` is never hardcoded or emitted in logs (`AppConfig.__repr__` / `__str__` use `mask_api_key()`, and `SecretRedactingFilter` scrubs active secrets from all Python `logging` records).
- `ConfigManager.save()` writes to a temporary file in the config directory, applies `0o600` permissions on POSIX systems, and atomically replaces `config.json`.

---

## 6. Testing Strategy

All `src/core/` modules are covered by `pytest` unit tests under `tests/`:

- **No Live External Calls:** Tests mock `google.genai.Client` and `imageio_ffmpeg.get_ffmpeg_exe` / `asyncio.create_subprocess_exec`.
- **Pipeline Coverage:** Verifies single-file execution, batch skipping of existing `*_notes.md`, polling transitions (`PROCESSING` -> `ACTIVE`, `PROCESSING` -> `FAILED`), rate-limit error propagation, and `finally` cleanup on both success and failure paths.
- **Prompt & Config Coverage:** Verifies `{party_info}` rendering, default prompt reset, preset CRUD, and `platformdirs` path isolation using `tmp_path`.

---

## 7. Packaging & Cross-Platform Distribution

- **Runtime Entrypoint:** `src/main.py` configures logging and launches the Flet 1.x desktop application (`ft.run(_flet_main)`). `DnDScribeApp` uses Flet services (`ft.FilePicker` via `page.services`), `NavigationDrawer`, `safe_update()` (guarding detached Flet 1.x control updates), and `page.run_task()` for responsive async execution.
- **Flet Packaging:** `pyproject.toml` defines `[tool.flet]` metadata so `flet build windows` (`.exe` / MSIX) and `flet build macos` (`.app`) or `flet pack` can bundle Python, Flet, and `imageio-ffmpeg`'s platform binary into a self-contained desktop executable.
- **Cross-Platform Considerations:** Paths use `pathlib.Path` exclusively, subprocess flags avoid shell invocation (`shell=False`), and UI layouts adapt cleanly to Windows and macOS window sizing.
