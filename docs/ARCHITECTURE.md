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
├── .github/
│   └── workflows/
│       ├── ci.yml                 # Cross-platform pytest, ruff, and mypy CI
│       └── release.yml            # Tagged portable builds (Windows x64 & macOS arm64)
├── .agent/
│   └── rules/
│       └── project-standards.md   # Workspace AI enforcement rules
├── docs/
│   ├── ARCHITECTURE.md            # Technical architecture (this document)
│   └── USAGE.md                   # End-user guide & session workflow
├── packaging/
│   └── DnD Scribe.exe.config      # Windows .NET loadFromRemoteSources runtime config
├── src/
│   ├── __init__.py
│   ├── main.py                    # Desktop entrypoint launching pywebview
│   ├── core/
│   │   ├── __init__.py
│   │   ├── audio_converter.py     # imageio-ffmpeg transcoding & silence-aligned splitting
│   │   ├── config_manager.py      # Pydantic schemas & platformdirs persistence
│   │   ├── exceptions.py          # Domain errors (Auth, Quota, Audio, Pipeline)
│   │   ├── gemini_client.py       # google-genai wrapper (models, files, generate)
│   │   ├── notes_tools.py         # Notes splitting, atomic Find & Replace, glossary extraction
│   │   ├── os_utils.py            # Cross-platform open file / reveal folder helpers
│   │   ├── pipeline.py            # Single-file, chunked, & batch async processing engine
│   │   ├── preflight.py           # Pre-flight queue & live Gemini API token estimator
│   │   ├── pricing.py             # Indicative Paid Tier USD cost estimator
│   │   └── prompts.py             # Prompts, {party_info} & {output_language} injection
│   └── ui/
│       ├── __init__.py
│       ├── app.py                 # pywebview window creation, frozen paths, & app icon
│       ├── bridge.py              # Thread-safe Python <-> JS DesktopBridge
│       ├── assets/                # Cross-platform desktop app icons
│       │   ├── icon.icns          # macOS app bundle icon
│       │   ├── icon.ico           # Windows multi-resolution executable icon
│       │   └── icon.png           # 512x512 transparent master PNG icon
│       └── web/
│           ├── index.html         # Single-page Emerald Grimoire UI markup (data-i18n)
│           ├── styles.css         # Offline Dark Obsidian Emerald & Crisp Paper Light themes
│           ├── i18n.js            # Offline runtime localization loader (EN / IT)
│           ├── app.js             # State management, auto-save, Notes Reader & Drag & Drop
│           ├── fonts/             # Bundled OFL variable .woff2 fonts (Fraunces, Inter, JetBrains Mono)
│           │   ├── fraunces-latin.woff2
│           │   ├── fraunces-latin-ext.woff2
│           │   ├── inter-latin.woff2
│           │   ├── inter-latin-ext.woff2
│           │   ├── jetbrains-mono-latin.woff2
│           │   └── OFL-NOTICE.txt
│           └── locales/
│               ├── en.json        # Default English UI translation bundle
│               └── it.json        # Italian UI translation bundle
├── tests/
│   ├── __init__.py
│   ├── conftest.py                # Shared fixtures & mocks
│   ├── test_app_packaging.py      # Frozen path, icon selection, & header checks
│   ├── test_audio_converter.py
│   ├── test_config_manager.py
│   ├── test_gemini_client.py
│   ├── test_i18n.py               # en.json / it.json key & placeholder parity checks
│   ├── test_notes_tools.py
│   ├── test_os_utils.py
│   ├── test_pipeline.py
│   ├── test_preflight.py
│   ├── test_pricing.py
│   ├── test_prompts.py
│   ├── test_ui_bridge.py
│   └── test_web_assets.py         # Static DOM/i18n/DesktopBridge binding checks
├── .gitignore
├── CHANGELOG.md
├── CONTRIBUTING.md
├── dnd-scribe.spec                # Reproducible PyInstaller portable build spec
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

### 2-Phase Pipeline & Long Audio Chunking
DnD Scribe processes every recording in two distinct phases:
1. **Phase 1 — Audio Diarized Transcription (`chunk_prompt`):**
   - During mono 64 kbps MP3 transcoding, `AudioConverter.convert_to_mono_mp3(..., trim_silence=True)` applies `CONSERVATIVE_SILENCE_REMOVE_FILTER` (`silenceremove=stop_periods=-1:stop_duration=2.5:stop_threshold=-42dB:stop_silence=0.75:detection=rms`, enabled by default in `AppConfig` and `QUALITY_PRESETS["balanced"]`) in a single pass and logs duration + estimated audio token savings.
   - Converted mono MP3s are cached atomically under `platformdirs.user_cache_dir("dnd-scribe", appauthor=False)/audio_cache/` (`default_audio_cache_dir()`, keyed by resolved path, file size, mtime, format, and `trim_silence`, pruned LRU to `MAX_CACHED_AUDIO_FILES = 10`) so resumed or repeated runs skip redundant `ffmpeg` conversion.
   - When `ChunkingConfig.enabled` is `True` (default on all plans to prevent long-context compression and hallucinations) and the normalized MP3 exceeds `chunk_duration_minutes` (`60` min default), `AudioConverter.split_mp3_into_chunks()` runs `ffmpeg silencedetect` within `±90s` of each target boundary and slices via stream copy (`-c copy`), adding `overlap_seconds` (`60s` default) lead-in to parts `2..N`.
   - `render_chunk_prompt()` injects `{party_info}`, `{output_language}`, optional `{campaign_glossary}`, and the trailing dialogue lines of Part `N-1`, instructing Gemini to produce *only* the cleaned diarized transcript without duplicating lines or off-topic chatter.
   - Completed chunks are checkpointed as `ChunkCheckpointEntry` under `platformdirs.user_cache_dir("dnd-scribe", appauthor=False)/checkpoints/` (`default_checkpoint_dir()`) so daily RPD limits or interruptions resume cleanly. `inspect_checkpoint()` returns a lightweight `CheckpointStatus` for Pre-Flight visibility, and `discard_checkpoint()` removes a matching checkpoint JSON so users can restart cleanly.
2. **Phase 2 — Global Summary Generation (`summary_prompt`):**
   - After all Phase 1 transcripts are collected, sanitized via `strip_chunk_artifacts()` (removing residual part footers and `---` boundary separators), and joined continuously, `render_summary_prompt()` sends the full transcript in a single text-only `GeminiClient.generate_text()` call (using `summary_model` when configured, or falling back to `selected_model`) to produce one unified `## 1. Structured Session Summary`.
   - `_assemble_session_markdown()` writes atomically (`_write_text_atomically`) with exactly one `## 1. Structured Session Summary` followed by one continuous `## 2. Cleaned Diarized Transcript`, then deletes the checkpoint. `TranscriptionPipeline.regenerate_summary()` re-runs only this Phase 2 call on existing `*_notes.md` files via `extract_transcript_from_notes()` without touching `ffmpeg` or uploading audio.
3. **API Tier Pacing & Retries:**
   - **Free Tier (`is_free_tier=True`):** `TranscriptionPipeline` waits `effective_request_delay_seconds` (`65s` default) between chunks, before Phase 2, and between batch files.
   - **Paid Tier (`is_free_tier=False`):** `effective_request_delay_seconds` resolves to `0`, running chunks and batch files back-to-back while preserving automatic backoff retries for unexpected `429` or `503` errors. During Phase 1 multi-chunk transcription, `_transcribe_chunks_phase1()` also pipelines `_upload_and_wait_segment()` for the next uncheckpointed chunk in a background `asyncio.Task` while the current chunk generates, preserving `previous_transcript_tail` continuity and guaranteeing remote cleanup of both active and prefetched uploads inside `finally` blocks.

---

## 4. Gemini API Integration & Pre-Flight (`google-genai`)

`src/core/gemini_client.py` encapsulates all `google.genai` SDK calls:

- **Dynamic Model Discovery & Smart Filtering:** `GeminiClient.list_generate_content_models()` materializes the `client.models.list()` pager off the event loop via `asyncio.to_thread` and filters models supporting `"generateContent"` (checking `supported_actions` with `supported_generation_methods` fallback), capturing live `input_token_limit` and `output_token_limit`. `filter_transcription_models()` applies `parse_gemini_version()` and `is_preview_or_dated_model()` to retain only **Gemini 4+** models with at least `100,000` input tokens, excluding image/TTS/live-audio/robotics/embedding modalities, sorting newest versions first, and hiding preview/experimental/dated/deprecated builds unless the user enables **Show preview & dated models**.
- **On-Demand Model Metadata:** `GeminiClient.get_model_info()` calls `client.models.get(model=...)` to resolve live token limits for a saved model during pre-flight inspection.
- **Pre-Flight Inspection (`src/core/preflight.py`):** `inspect_input_target()` probes recording durations via `AudioConverter.get_audio_duration()`, estimates audio tokens (`~32 tokens/sec`), compares request size against the selected model's live `input_token_limit` and the `250K TPM` Free Tier threshold, attaches `CheckpointStatus` summaries for matching multi-chunk checkpoints via `inspect_checkpoint()`, emits structured i18n-ready `warning_codes` (`"exceeds_model_context"`, `"exceeds_free_tier_tpm"`), and attaches Paid Tier `CostEstimate` figures via `estimate_preflight_cost()` (returning `None` on Free Tier).
- **Indicative Paid Tier Pricing (`src/core/pricing.py`):** Provides `ModelPricing`, `CostEstimate`, `resolve_model_pricing()` (family-ordered substring matching for `flash-lite`, `flash`, `pro`, and conservative `standard` fallback), `estimate_preflight_cost()`, and `estimate_actual_cost()` based on indicative public USD per 1M token estimates (never live billing quotes, strictly hidden on Free Tier, and never written to `*_notes.md`). `DesktopBridge` also exposes `discard_checkpoint()` and tracks per-output `output_costs` (exposed in serialized state, `run_finished`, and `read_notes_file()["estimated_cost"]`, cleared when switching to Free Tier).
- **Files API Upload & Polling:** `GeminiClient.upload_audio()` uploads the temporary MP3 via `asyncio.to_thread`, and `GeminiClient.wait_until_active()` polls `client.files.get(name=...)` while state is `PROCESSING`, supporting `asyncio.Event` cancellation (`PipelineCancelledError`).
- **Token Usage Telemetry:** `generate_session_notes()` and `generate_text()` return `GenerationResult(text, usage)` containing `TokenUsage` (`prompt_tokens`, `candidates_tokens`, `thoughts_tokens`, `cached_tokens`, `total_tokens`) extracted from `response.usage_metadata`. Per-chunk usage is saved in `ChunkCheckpointEntry`, summed across Phase 1 and Phase 2 into `FileResult.usage` / `BatchSummary.usage`, and surfaced in UI logs and the preview header badge without polluting `*_notes.md`.
- **Thinking Optimization & Empty-Response Diagnostics:** `GeminiClient` configures per-phase `types.ThinkingConfig` (`phase1_thinking_mode="low"` by default for Phase 1 transcription to balance diarization accuracy and reasoning token cost, `phase2_thinking_mode="default"` for Phase 2 global synthesis). When `"off"` is selected, it attempts `thinking_budget=0` and automatically falls back across `ThinkingLevel.MINIMAL` -> `LOW` -> model default on HTTP `400` thinking-parameter errors *or* non-policy empty HTTP `200` responses. For terminal empty responses, `_generate_from_contents()` inspects `candidates[0].finish_reason`, `prompt_feedback.block_reason`, thought-only parts, and `usage_metadata` to surface actionable diagnostics (for example, `RECITATION` copyright blocks).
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
| `CampaignPreset` | `name: str`, `members: list[PartyMember]`, `glossary: str` | Named party roster & canonical glossary preset for quick campaign switching. |
| `ChunkingConfig` | `enabled: bool`, `is_free_tier: bool`, `chunk_duration_minutes: int`, `overlap_seconds: int`, `request_delay_seconds: int`, `max_rate_limit_retries: int`, `silence_search_window_seconds: int` | Long-audio splitting and API-tier pacing (`effective_request_delay_seconds` is `0` when `is_free_tier=False`). |
| `AppConfig` | `api_key: str`, `selected_model: str`, `summary_model: str`, `show_preview_models: bool`, `output_language: str`, `ui_language: str`, `theme: str`, `notify_on_complete: bool`, `sound_on_complete: bool`, `overwrite_existing: bool`, `trim_silence: bool`, `phase1_thinking_mode: str`, `phase2_thinking_mode: str`, `chunk_prompt: str`, `summary_prompt: str`, `active_preset: str \| None`, `presets: list[CampaignPreset]`, `working_roster: list[PartyMember]`, `working_glossary: str`, `last_input_dir: str \| None`, `enable_chunking: bool`, `is_free_tier: bool`, `chunk_duration_minutes: int`, `chunk_overlap_seconds: int`, `request_delay_seconds: int` | Persisted application settings, Phase 1/Phase 2 models, audio silence trimming (`trim_silence`), API tier (`is_free_tier`), per-phase thinking modes, 2-phase prompts, UI theme (`"dark"` or `"light"`), UI language (`"en"` or `"it"`, auto-detected via `detect_default_ui_language()` on first run), completion alert flags (`notify_on_complete`, `sound_on_complete`), presets, working roster, and canonical glossary. |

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

- **Runtime Entrypoint & Frozen Resource Resolution:** `src/main.py` configures logging and calls `run_desktop_app()` in `src/ui/app.py`, which resolves bundled assets via `resolve_resource_root()`, `resolve_web_dir()`, and `resolve_app_icon_path()` (reading under `Path(sys._MEIPASS) / "src" / "ui"` in PyInstaller frozen builds, enforcing `.ico` on Windows for WinForms `System.Drawing.Icon`, and preferring `.icns` on macOS). It binds `DesktopBridge` to a `pywebview` window (`http_server=True`, dark background `#111113`), passes the resolved `icon` path to `webview.start()`, and attaches native document-level drag-and-drop listeners via `attach_drag_and_drop()` (`webview.dom.DOMEventHandler`, guarded safely when `window.dom` is unavailable). The frontend registers capture-phase `window` drag listeners so the dropzone visual glow works cleanly despite `stop_propagation=True`.
- **Offline Bilingual i18n & "Emerald Grimoire" UI:** `src/ui/web/i18n.js` loads `locales/en.json` (always kept as fallback) and `locales/it.json` relative to `index.html`, exposing `window.dndI18n` for instant runtime translation without reloads while keeping the technical **Activity Log** strictly in English. `styles.css` declares `@font-face` rules for the locally bundled OFL variable `.woff2` fonts (**Fraunces**, **Inter**, and **JetBrains Mono**) under `src/ui/web/fonts/` and defines offline Dark Obsidian Emerald and Crisp Paper Light palettes, dropzone loading spinner, **9-color non-repeating speaker tags** (emerald DM + 8 sequential player slots pre-seeded from the active roster), fullscreen Notes Reader styling, and responsive layouts. `app.js` implements guided onboarding, `Basic | Advanced` auto-save Settings (mirroring the Phase 1 model selector in both tabs, serialized saves always passing `skip_model_refresh: true` and skipping redundant preflight audio probes when only API key or prompts change), extended XSS-safe Markdown rendering (`ul`, `ol`, `blockquote`, pipe `table`), Unicode-aware Quick Fix Find & Replace, offline glossary chips, elapsed timer, and Web Audio completion chime.
- **Thread-Safe Unified Input Selection, Live Refresh & Safe External Links:** `DesktopBridge.select_input_path()` guards `_input_mode`, `_selected_input_path`, and `_last_preflight` with a `threading.RLock()` for concurrent DOM event callbacks, rejects input changes while a run is active (`error_code="run_in_progress"`), validates path existence and audio extensions (`path_not_found`, `unsupported_format`), auto-detects `"file"` vs. `"folder"` mode, emits `"input_loading"` before probing duration, refreshes pre-flight asynchronously via `_refresh_preflight_async()`, and optionally emits `"input_selected"` or `"input_error"` JS events. `_execute_background_task()` also awaits `_refresh_preflight_async()` before emitting `run_finished` / `run_error` so interrupted runs surface Checkpoint Resume / Start Fresh banners immediately. `browse_input()` delegates selected dialog paths to `select_input_path()`, `clear_input()` safely resets selection when idle, and `open_external_url()` delegates strictly validated `http`/`https` links to `src/core/os_utils.py`.
- **PyInstaller Packaging & GitHub Actions CI/CD:** `dnd-scribe.spec` builds portable `--onedir --windowed` bundles (`DnD Scribe.exe` on Windows, `DnD Scribe.app` on macOS) bundling `src/ui/web/`, `src/ui/assets/`, `certifi`, `imageio_ffmpeg`, and platform-specific `pywebview` backends (`pythonnet`/`clr_loader`/`winforms`/`edgechromium` on Windows; `cocoa`/`pyobjc` on macOS). On Windows, `packaging/DnD Scribe.exe.config` (`<loadFromRemoteSources enabled="true" />`) is copied beside `DnD Scribe.exe` and `configure_windows_clr_runtime()` in `src/main.py` sets `PYTHONNET_NETFX_CONFIG_FILE` before importing `src.ui.app`, preventing .NET Framework from blocking `Python.Runtime.dll` inside downloaded `.zip` archives carrying Windows Mark of the Web (`Zone.Identifier`). Also on Windows, `AudioConverter._run_ffmpeg()` passes `subprocess.CREATE_NO_WINDOW` (omitted on POSIX/macOS) so background `ffmpeg` runs never flash console windows in GUI builds. `pyproject.toml` includes `"src.ui" = ["web/*", "web/locales/*", "web/fonts/*", "assets/*"]`. `.github/workflows/ci.yml` runs `pytest`, `ruff`, and `mypy src` on Ubuntu, Windows, and macOS (`3.10` and `3.12`), while `.github/workflows/release.yml` validates tag versions against `src.__version__`, builds and smoke-checks Windows x64 and macOS arm64 portable `.zip` archives (`Compress-Archive` / `codesign --deep --sign -` + `ditto`), generates `SHA256SUMS.txt`, and publishes a draft GitHub Release.
- **Cross-Platform Considerations:** Paths use `pathlib.Path` exclusively, `src/core/os_utils.py` handles Windows/macOS/Linux file opening, validated `open_external_url()`, and fail-safe desktop notifications (`send_desktop_notification()`, passing text via environment variables or `argv` with zero third-party dependencies), `src/core/notes_tools.py` provides Markdown section splitting (`split_notes_sections()`), literal atomic Find & Replace (`replace_in_notes_file()`), and offline entity extraction (`extract_glossary_suggestions()` / `merge_glossary_terms()`), `QUALITY_PRESETS` defines `"balanced"`, `"free_tier"`, and `"max_quality"` profiles in `src/core/config_manager.py`, and the UI uses native WebView2 (Windows) and WebKit (macOS) with zero external CDN dependencies.
