# DnD Scribe — Technical Architecture

> Technical breakdown of DnD Scribe's modular codebase, pywebview desktop bridge, async processing pipeline, Gemini API integration, configuration schemas, and packaging strategy.

---

## 1. Architectural Principles

DnD Scribe enforces strict architectural boundaries to ensure maintainability, testability, and responsive desktop UX:

1. **Strict Core / UI Separation:**
   - `src/core/` contains pure Python business logic, configuration persistence, audio transcoding & splitting, Gemini API communication, pre-flight inspection, OS file helpers, and pipeline orchestration. It has **zero** imports from `webview`.
   - `src/ui/` contains the `pywebview` window launcher, the thread-safe `DesktopBridge`, and offline static web assets (`src/ui/web/`). It **never** imports `google.genai`, `imageio_ffmpeg`, or `subprocess`.
2. **Non-Blocking Async Execution:**
   - `DesktopBridge` runs a dedicated background `asyncio` event loop thread for audio conversion, splitting, file uploads, polling, and LLM inference, streaming JSON progress events back to the WebView via `window.evaluate_js(...)`.
3. **Zero External OS Dependencies:**
   - Audio preprocessing and silence detection rely on `imageio-ffmpeg`, which ships a prebuilt `ffmpeg` binary per platform, eliminating manual user setup on Windows and macOS.
4. **Strict Typing & Validation:**
   - All Python modules follow PEP 8, pass `mypy --strict`, and validate settings, presets, checkpoints, and pre-flight reports with Pydantic v2 models.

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
│   ├── main.py                    # Desktop entrypoint launching pywebview
│   ├── core/
│   │   ├── __init__.py
│   │   ├── audio_converter.py     # imageio-ffmpeg transcoding & silence-aligned splitting
│   │   ├── config_manager.py      # Pydantic schemas & platformdirs persistence
│   │   ├── exceptions.py          # Domain errors (Auth, Quota, Audio, Pipeline)
│   │   ├── gemini_client.py       # google-genai wrapper (models, files, generate)
│   │   ├── os_utils.py            # Cross-platform open file / reveal folder helpers
│   │   ├── pipeline.py            # Single-file, chunked, & batch async processing engine
│   │   ├── preflight.py           # Pre-flight queue & live Gemini API token estimator
│   │   └── prompts.py             # Prompts, {party_info} & {output_language} injection
│   └── ui/
│       ├── __init__.py
│       ├── app.py                 # pywebview window creation & lifecycle wiring
│       ├── bridge.py              # Thread-safe Python <-> JS DesktopBridge
│       └── web/
│           ├── index.html         # Single-page minimalist UI markup
│           ├── styles.css         # Offline Light & Dark theme styling
│           └── app.js             # Frontend state, pre-flight UI & Markdown preview
├── tests/
│   ├── __init__.py
│   ├── conftest.py                # Shared fixtures & mocks
│   ├── test_audio_converter.py
│   ├── test_config_manager.py
│   ├── test_gemini_client.py
│   ├── test_pipeline.py
│   ├── test_preflight.py
│   ├── test_prompts.py
│   └── test_ui_bridge.py
├── .gitignore
├── CONTRIBUTING.md
├── GEMINI.md
├── LICENSE
├── pyproject.toml
└── requirements.txt
```

> [!NOTE]
> The legacy prototype script `main.py` at the repository root serves as the historical reference starting point and is excluded from Ruff/package discovery.

---

## 3. Async Processing Pipeline

Each session recording flows through an isolated, resource-safe pipeline with guaranteed cleanup in `finally` blocks:

```mermaid
flowchart TD
    A["Input Selection (Single File or Batch Folder)"] --> B["Pre-Flight Inspection (Duration & Gemini API Limits)"]
    B --> C{"Output *_notes.md Exists & Not Overwrite?"}
    C -- "Yes (Batch Mode)" --> D["Skip File & Emit Log Event"]
    C -- "No" --> E["Convert to Mono 64 kbps MP3 in Temp Dir (imageio-ffmpeg)"]
    E --> F["Upload Temp MP3 (or Chunks) to Gemini Files API"]
    F --> G{"Poll File State (PROCESSING -> ACTIVE)"}
    G -- "PROCESSING" --> G
    G -- "FAILED / Timeout" --> H["Raise Pipeline Error & Surface to UI"]
    G -- "ACTIVE" --> I["Call generate_content with Formatted Prompt"]
    I --> J["Write <stem>_notes.md Alongside Source Audio"]
    J --> K["Finally: Delete Remote Gemini File & Remove Temp MP3"]
    H --> K
```

### Key Pipeline Guarantees
- **Supported Extensions:** `.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg` (case-insensitive).
- **Audio Normalization:** Always transcodes to mono (`-ac 1`), 64 kbps (`-b:a 64k`) MP3 in a unique temporary directory via `tempfile.TemporaryDirectory` so source audio files are never mutated.
- **Skip / Overwrite Logic:** In batch folder mode, `<source_stem>_notes.md` is checked before conversion or upload; users can override this via `overwrite_existing`.
- **Guaranteed Cleanup:** Both temporary local MP3s/chunks and uploaded Gemini File objects are cleaned up inside `finally` blocks—even on cancellation or API failure.

### Long Audio Chunking (Free Tier Mode)
When `ChunkingConfig.enabled` is `True` and the normalized MP3 exceeds `chunk_duration_minutes` (default `60` min):
1. **Silence-Aligned Splitting:** `AudioConverter.split_mp3_into_chunks()` runs `ffmpeg silencedetect` within `±90s` of each target boundary and slices via stream copy (`-c copy`), adding `overlap_seconds` (`60s` default) lead-in to parts `2..N`.
2. **Conditional Continuity Hand-off:** `render_chunk_prompt()` passes a rolling summary plus the trailing lines of Part `N-1`, instructing Gemini to skip lines already transcribed while safely ignoring off-topic table chatter in the overlap window.
3. **Cooldown Pacing, Retries & Checkpoints:** `TranscriptionPipeline` waits `request_delay_seconds` (`65s` default) between API calls, automatically retries transient per-minute `429` errors as well as temporary `503 UNAVAILABLE` / `5xx` server spikes (`10s`, `25s`, `45s` exponential backoff), and saves each completed `ChunkCheckpointEntry` under `platformdirs.user_cache_dir("dnd-scribe", appauthor=False)/checkpoints/` so daily RPD limits or interruptions resume cleanly.
4. **Map-Reduce Synthesis:** After all chunks complete, `GeminiClient.generate_text()` merges per-chunk summaries into one unified `Structured Session Summary`, and the cleaned transcripts are stitched in chronological order before deleting the checkpoint.

---

## 4. Gemini API Integration & Pre-Flight (`google-genai`)

`src/core/gemini_client.py` encapsulates all `google.genai` SDK calls:

- **Dynamic Model Discovery & Smart Filtering:** `GeminiClient.list_generate_content_models()` materializes the `client.models.list()` pager off the event loop via `asyncio.to_thread` and filters models supporting `"generateContent"` (checking `supported_actions` with `supported_generation_methods` fallback), capturing live `input_token_limit` and `output_token_limit`. `filter_transcription_models()` applies `parse_gemini_version()` and `is_preview_or_dated_model()` to retain only **Gemini 4+** models with at least `100,000` input tokens, excluding image/TTS/live-audio/robotics/embedding modalities, sorting newest versions first, and hiding preview/experimental/dated/deprecated builds unless the user enables **Show preview & dated models**.
- **On-Demand Model Metadata:** `GeminiClient.get_model_info()` calls `client.models.get(model=...)` to resolve live token limits for a saved model during pre-flight inspection.
- **Pre-Flight Inspection (`src/core/preflight.py`):** `inspect_input_target()` probes recording durations via `AudioConverter.get_audio_duration()`, estimates audio tokens (`~32 tokens/sec`), compares request size against the selected model's live `input_token_limit` and the `250K TPM` Free Tier threshold, and builds `PreflightReport` before execution starts.
- **Files API Upload & Polling:** `GeminiClient.upload_audio()` uploads the temporary MP3 via `asyncio.to_thread`, and `GeminiClient.wait_until_active()` polls `client.files.get(name=...)` while state is `PROCESSING`, supporting `asyncio.Event` cancellation (`PipelineCancelledError`).
- **Error Mapping:** Translates SDK and HTTP errors into typed domain exceptions (`src/core/exceptions.py`):
  - Quota / Rate-limit errors (`429` / `RESOURCE_EXHAUSTED`) -> `RateLimitError`
  - Authentication / invalid key errors (`401` / `403`) -> `AuthenticationError`
  - Transient network or server errors (`5xx` / `503 UNAVAILABLE`) -> `GeminiServiceError` (marked `is_transient=True` for automatic backoff retry)

---

## 5. Configuration & Persistence Schema

Configuration is modeled with **Pydantic v2** in `src/core/config_manager.py` and persisted atomically as `config.json` in `platformdirs.user_config_dir("dnd-scribe", appauthor=False)`:

- **Windows:** `%LOCALAPPDATA%\dnd-scribe\config.json`
- **macOS:** `~/Library/Application Support/dnd-scribe/config.json`

### Core Data Models

| Model | Fields | Purpose |
| :--- | :--- | :--- |
| `PartyMember` | `player_name: str`, `character_name: str`, `is_dm: bool` | Represents one participant at the table (`extra="ignore"` preserves compatibility with legacy configs). |
| `CampaignPreset` | `name: str`, `members: list[PartyMember]` | Named party roster preset for quick campaign switching. |
| `ChunkingConfig` | `enabled: bool`, `chunk_duration_minutes: int`, `overlap_seconds: int`, `request_delay_seconds: int`, `max_rate_limit_retries: int`, `silence_search_window_seconds: int` | Long-audio splitting and Free Tier rate-limit pacing parameters. |
| `AppConfig` | `api_key: str`, `selected_model: str`, `show_preview_models: bool`, `output_language: str`, `theme: str`, `overwrite_existing: bool`, `system_prompt: str`, `active_preset: str \| None`, `presets: list[CampaignPreset]`, `working_roster: list[PartyMember]`, `last_input_dir: str \| None`, `enable_chunking: bool`, `chunk_duration_minutes: int`, `chunk_overlap_seconds: int`, `request_delay_seconds: int` | Persisted application settings, UI theme (`"dark"` or `"light"`), presets, and working roster. |

### Security & Secret Handling
- `GEMINI_API_KEY` is never hardcoded or emitted in logs (`AppConfig.__repr__` / `__str__` use `mask_api_key()`, and `SecretRedactingFilter` scrubs active secrets from all Python `logging` records).
- `ConfigManager.save()` writes to a temporary file in the config directory, applies `0o600` permissions on POSIX systems, and atomically replaces `config.json`.

---

## 6. Testing Strategy

All `src/core/` modules and `src/ui/bridge.py` are covered by `pytest` unit tests under `tests/`:

- **No Live External Calls:** Tests mock `google.genai.Client` and `imageio_ffmpeg.get_ffmpeg_exe` / `asyncio.create_subprocess_exec`.
- **Pipeline & Pre-Flight Coverage:** Verifies single-file execution, batch skip/overwrite, chunked Map-Reduce & checkpoint resume, transient `429` retry, polling transitions, pre-flight Gemini context warnings, and `finally` cleanup on both success and failure paths.
- **Bridge, Prompt & Config Coverage:** Verifies `DesktopBridge` state transitions (including clearing stale paths on mode switch), `{party_info}` & `{output_language}` rendering, preset CRUD, legacy `role_or_class` migration safety, and `platformdirs` isolation using `tmp_path`.

---

## 7. Packaging & Cross-Platform Distribution

- **Runtime Entrypoint:** `src/main.py` configures logging and calls `run_desktop_app()` in `src/ui/app.py`, which binds `DesktopBridge` to a `pywebview` window (`http_server=True`) serving `src/ui/web/index.html`.
- **PyInstaller Packaging:** Package `src/ui/web/` assets (`--add-data`) and `--collect-all imageio_ffmpeg` on the target OS to produce standalone Windows (`.exe`) and macOS (`.app`) binaries.
- **Cross-Platform Considerations:** Paths use `pathlib.Path` exclusively, `src/core/os_utils.py` handles Windows/macOS/Linux file opening cleanly, and the UI uses native WebView2 (Windows) and WebKit (macOS) with zero external CDN dependencies.
