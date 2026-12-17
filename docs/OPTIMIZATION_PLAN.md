# DnD Scribe — Cost, Quality & Performance Optimization Plan

> Ordered implementation roadmap for token visibility, thinking optimization, silence trimming, campaign glossary consistency, split-model Phase 2 execution, summary-only regeneration, and Paid Tier upload/poll pipelining (excluding Batch APIs).

---

## Implementation Sequence (1 Commit per Milestone)

### 1. Token Usage Extraction, Logging & UI Visibility
- **Core (`src/core/gemini_client.py`, `src/core/pipeline.py`):**
  - Introduce Pydantic models `TokenUsage` (`prompt_tokens`, `candidates_tokens`, `thoughts_tokens`, `cached_tokens`, `total_tokens`) and `GenerationResult(text, usage)`.
  - Extract `response.usage_metadata` from every Gemini call (Phase 1 chunks and Phase 2 summary).
  - Persist per-chunk `TokenUsage` in `ChunkCheckpointEntry` so resumed runs report accurate session totals.
  - Emit structured token summaries in progress events for each chunk, Phase 2, and final session totals (`FileResult.usage`), keeping `*_notes.md` strictly clean for NotebookLM.
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Surface per-chunk and session-total token counts in the Activity Log and display a compact token summary badge in the Generated Session Notes preview header.
- **Tests & Docs:** Unit tests for `TokenUsage` extraction/aggregation + documentation sync.

### 2. Per-Phase Thinking Optimization (`thinking_budget` / `thinking_level`)
- **Core (`src/core/config_manager.py`, `src/core/gemini_client.py`, `src/core/pipeline.py`):**
  - Add `phase1_thinking_mode` (`"off"` default; options `"off"`, `"low"`, `"default"`) and `phase2_thinking_mode` (`"default"` default; options `"off"`, `"low"`, `"default"`, `"high"`).
  - Build `types.GenerateContentConfig(thinking_config=...)` per phase.
  - For `"off"` mode, attempt `ThinkingConfig(thinking_budget=0)` with a safe fallback cascade on HTTP `400` thinking errors: `ThinkingLevel.MINIMAL` -> `ThinkingLevel.LOW` -> omit `thinking_config` with a warning log.
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Add compact Phase 1 and Phase 2 thinking selectors in Settings.
- **Tests & Docs:** Unit tests covering thinking config construction and `400` fallback cascade + documentation sync.

### 3. Optional Long-Silence Trimming (`ffmpeg silenceremove`)
- **Core (`src/core/config_manager.py`, `src/core/audio_converter.py`, `src/core/pipeline.py`):**
  - Add `trim_silence: bool = False` to `AppConfig`.
  - Apply conservative `silenceremove=stop_periods=-1:stop_duration=2.5:stop_threshold=-42dB:stop_silence=0.75:detection=rms` during `convert_to_mono_mp3()` when enabled (single-pass transcode, preserving natural breathing and low voices).
  - Log before/after recording duration and estimated saved audio tokens prior to chunking.
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Add optional *"Trim long silences (> 2.5s) before uploading"* toggle in Settings.
- **Tests & Docs:** Unit tests verifying `ffmpeg` arguments with/without `trim_silence` + documentation sync.

### 4. Campaign Glossary / Canonical Names
- **Core (`src/core/config_manager.py`, `src/core/prompts.py`, `src/core/pipeline.py`):**
  - Add `glossary: str = ""` to `CampaignPreset` and `working_glossary: str = ""` to `AppConfig` with `ConfigManager.get_active_glossary()`.
  - Support `{campaign_glossary}` injection in `DEFAULT_CHUNK_PROMPT` and `DEFAULT_SUMMARY_PROMPT` (cleanly omitted when empty).
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Add an auto-saved **Campaign Glossary / Canonical Names** section in **Party Roster**, stored alongside named Campaign Presets.
- **Tests & Docs:** Unit tests for glossary persistence, preset round-trip, and prompt injection + documentation sync.

### 5. Optional Phase 2 Summary Model (Split Model Selection)
- **Core (`src/core/config_manager.py`, `src/core/pipeline.py`):**
  - Add `summary_model: str = ""` to `AppConfig` (empty string falls back to `selected_model`).
  - Run Phase 2 text-only summary generation using `summary_model or model` and log the active Phase 2 model.
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Add an optional **Phase 2 Summary Model** dropdown in Settings (*"Same as Phase 1 model"* default).
- **Tests & Docs:** Unit tests verifying split Phase 1 / Phase 2 model routing + documentation sync.

### 6. "Regenerate Summary Only" (Phase 2 Re-Run Without Re-Uploading Audio)
- **Core (`src/core/prompts.py`, `src/core/pipeline.py`):**
  - Add `extract_transcript_from_notes()` to extract the existing `## 2. Cleaned Diarized Transcript` intact.
  - Add `TranscriptionPipeline.regenerate_summary()` performing a single text-only Phase 2 call with atomic temp-file replacement (`os.replace`) so the existing transcript is never risked.
- **UI (`src/ui/bridge.py`, `src/ui/web/`):**
  - Add `DesktopBridge.regenerate_summary(notes_path)` and a **Regenerate Summary** button in the Generated Session Notes preview card (and load existing `*_notes.md` for single-file inputs that already have notes).
- **Tests & Docs:** Unit tests for transcript extraction, atomic rewrite, and error safety + documentation sync.

### 7. Paid Tier Pipelining of Upload + Polling for Next Chunk
- **Core (`src/core/pipeline.py`):**
  - When `not chunking.is_free_tier`, prefetch `upload_audio` + `wait_until_active` for Chunk `N+1` in a background `asyncio.Task` while Gemini transcribes Chunk `N`.
  - Preserve `previous_transcript_tail` continuity 100% while eliminating sequential upload/processing latency.
  - Guarantee remote file cleanup of both active and prefetched uploads inside `finally` blocks on cancellation or errors.
- **Tests & Docs:** Unit tests verifying prefetched upload reuse and cleanup on cancellation/failure + documentation sync.
