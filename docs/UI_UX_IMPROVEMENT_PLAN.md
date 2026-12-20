# DnD Scribe — UI/UX, Localization & Workflow Improvement Plan

> Comprehensive, implementation-ready engineering roadmap covering the **"Grimoire Moderno"** visual redesign, bilingual **English / Italian** localization, intuitive UX overhaul (auto-save Settings, Basic vs. Advanced views, Drag & Drop, onboarding), enhanced Notes Reader (tabs, Quick Fix Find & Replace, assisted Glossary enrichment, separate Copy Recap), visible checkpoint management, indicative Paid Tier cost estimates, desktop notifications & Web Audio chime, and complete removal of `NotebookLM` references.
>
> This document is intentionally self-contained so any AI coding agent or contributor without prior conversation context can execute each milestone cleanly (1 commit per milestone).

---

## 1. Executive Overview & Confirmed Decisions

### Core Goals
1. **Tool-Agnostic Output:** Remove all hardcoded references to `NotebookLM` from UI text, default prompt templates, package metadata, and repository documentation. Output remains clean, portable Markdown (`*_notes.md`).
2. **Bilingual Interface (`en` / `it`):** Ship offline static translation bundles (`src/ui/web/locales/en.json`, `src/ui/web/locales/it.json`) with instant runtime switching from the sidebar and automatic OS locale detection on first launch.
3. **"Grimoire Moderno" Visual Identity:** Combine modern desktop app clarity (Linear / Obsidian restraint) with refined editorial TTRPG warmth:
   - **Dark theme:** Warm obsidian/ink surfaces with burnished gold accents.
   - **Light theme:** Soft parchment surfaces with warm dark ink and bronze/amber accents.
   - **Typography:** Offline editorial serif for brand, headers, and notes headings; clean system sans-serif for controls/forms; monospace for technical logs and prompt editors.
4. **Intuitive, Low-Friction UX:**
   - 3-step guided onboarding card shown until an API key and model are configured.
   - **Basic vs. Advanced** Settings sub-tabs with **consistent auto-save** across all fields and 3 one-click quality presets.
   - Native **Drag & Drop** with automatic single-file vs. batch-folder detection.
   - Quick **Active Campaign Preset** switcher directly in the **Transcribe** view header.
   - Human-friendly Pre-Flight summary (duration, chunks/parts, status, and Paid Tier indicative USD cost) with technical details kept secondary.
   - Streamlined sidebar featuring a clickable API Health Pill instead of raw context/chunking specs.
   - Clean execution progress view with elapsed timer and technical **Activity Log collapsed by default**.
5. **High-Value TTRPG Workflow Features:**
   - Enhanced Notes Reader with **`Summary | Transcript | Full`** tabs, color-coded speakers, in-notes search, fullscreen reader mode, and extended safe Markdown rendering (ordered lists, blockquotes, tables).
   - **Separate Quick Copy:** *Copy Recap* (summary only, ideal for Discord/WhatsApp) vs. *Copy Full Markdown*.
   - **Quick Fix (Find & Replace)** inside the Notes Reader with live match counting, case/whole-word options, and atomic file replacement.
   - **Offline Assisted Campaign Glossary Enrichment:** Extract candidate proper nouns (NPCs, locations, factions, deities) from generated summaries with zero API cost and offer one-click `+ Term` chips.
   - **Visible Checkpoint Management:** Detect and display saved partial chunk progress in Pre-Flight with *Resume* / *Start Fresh (Discard Checkpoint)* controls.
   - **Indicative Paid Tier Cost Estimation:** Display approximate USD costs (`~$0.xx`) in Pre-Flight and post-run headers on Paid Tier only (hidden on Free Tier).
   - **Completion Alerts:** Optional cross-platform desktop notification and gentle offline Web Audio API chime when a run finishes.

### Confirmed Product Decisions
- **Cost Estimates:** Shown **only on Paid Tier** as indicative USD figures (`~$0.xx`) with an approximate-estimate disclaimer tooltip; hidden on Free Tier.
- **Settings Persistence:** Use **auto-save** across all Settings fields (immediate for toggles/selects/buttons; ~400ms debounced for text/number/prompt inputs), keeping explicit action buttons only for **Load Models** and prompt **Reset to Default**.
- **Explicit Non-Goal (Deferred):** *Session History / Recent Sessions Library* is **out of scope** for this roadmap. It will be designed in a future plan once dedicated campaign and session data organization is specified.

---

## 2. Mandatory Repository Standards & Constraints

Every agent executing milestones from this plan MUST obey `GEMINI.md` and `.agent/rules/project-standards.md`:

1. **Strict Core / UI Separation:**
   - `src/core/` owns business logic, `platformdirs` persistence, `imageio-ffmpeg`, `google-genai`, pricing, notes tools, checkpoint helpers, OS helpers, and async orchestration. **NEVER** import `webview` inside `src/core/`.
   - `src/ui/` owns `pywebview` window creation, `DesktopBridge`, and offline static web assets (`src/ui/web/`). **NEVER** import `google.genai`, `imageio_ffmpeg`, or `subprocess` inside `src/ui/`.
2. **English Codebase & Localization Policy (updated in Milestone 1):**
   - All source code, identifiers, comments, Google-style docstrings, technical logs, commit messages, documentation files, and the default UI locale (`en.json`) MUST be written in clear, idiomatic **English**.
   - Translated UI string bundles under `src/ui/web/locales/` (such as `it.json`) are explicitly permitted.
3. **Typing, Validation & Security:**
   - PEP 8 formatting, strict Python `typing` annotations compatible with `mypy --strict`, Pydantic v2 `BaseModel` schemas, and Google-style docstrings for all public modules, classes, functions, and methods.
   - Never hardcode, commit, or log `GEMINI_API_KEY`. Keep `SecretRedactingFilter` active and mask keys in UI inputs and `__repr__`.
   - Write configuration and notes files atomically via same-directory temporary file + `os.replace`, applying `0o600` permissions on POSIX for `config.json`.
   - Clean up temporary `.mp3` files and remote Gemini Files API uploads inside `finally` blocks.
4. **Unit Testing & Documentation Discipline:**
   - Mock `google-genai`, `imageio-ffmpeg`, and `subprocess.Popen` in unit tests; never make live API calls or run real audio transcoding in `pytest`.
   - Update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md` as part of every milestone that alters features, schemas, dependencies, build steps, or files.
5. **Quality Gates (Run After Every Milestone):**
   ```bash
   pytest -v
   ruff check .
   mypy src
   ```

---

## 3. Existing Codebase Reference Map

Key verified entry points in the current repository (as of commit `d7de2a0`):

| Area | Path | Relevant Existing Symbols |
| :--- | :--- | :--- |
| Config & persistence | `src/core/config_manager.py` | `APP_NAME`, `SUPPORTED_OUTPUT_LANGUAGES`, `PHASE1_THINKING_MODES`, `PHASE2_THINKING_MODES`, `PartyMember`, `CampaignPreset`, `ChunkingConfig`, `AppConfig`, `ConfigManager` |
| Prompts & parsing | `src/core/prompts.py` | `DEFAULT_CHUNK_PROMPT`, `DEFAULT_SUMMARY_PROMPT`, `_TRANSCRIPT_HEADING_PATTERN`, `extract_transcript_from_notes()` |
| Gemini client | `src/core/gemini_client.py` | `ModelInfo`, `TokenUsage`, `GenerationResult`, `GeminiClient` |
| Pipeline & checkpoints | `src/core/pipeline.py` | `PipelineStage`, `ProgressEvent`, `FileResult`, `BatchSummary`, `ChunkCheckpointEntry`, `SessionCheckpoint`, `_compute_session_fingerprint()`, `_write_text_atomically()`, `TranscriptionPipeline` |
| Pre-flight | `src/core/preflight.py` | `GEMINI_AUDIO_TOKENS_PER_SECOND` (`32`), `PROMPT_OVERHEAD_TOKENS` (`2_500`), `FREE_TIER_TPM_WARNING_THRESHOLD` (`250_000`), `PreflightFileItem`, `PreflightReport`, `inspect_input_target()` |
| OS helpers | `src/core/os_utils.py` | `open_path_in_default_app()`, `reveal_in_file_manager()` |
| Window launcher | `src/ui/app.py` | `WEB_DIR`, `run_desktop_app()` (`pywebview 6.2.1`, `http_server=True`, `window.dom` created on `Window.__init__`, `webview.dom.DOMEventHandler`) |
| Bridge | `src/ui/bridge.py` | `DesktopBridge` (`_serialize_config_state`, `refresh_models`, `save_settings`, `set_output_language`, `set_theme`, `set_api_plan`, `set_overwrite_existing`, `enable_chunking_quick`, `set_working_roster`, `set_working_glossary`, `select_preset`, `save_preset`, `delete_preset`, `set_input_mode`, `browse_input`, `refresh_preflight`, `start_transcription`, `cancel_transcription`, `regenerate_summary`, `read_notes_file`, `open_file`, `open_folder`) |
| Web UI | `src/ui/web/` | `index.html`, `styles.css`, `app.js` (note existing CSS token bug: `app.js` references `var(--rose)` in 3 places instead of `var(--danger)`) |

---

## 4. Ordered Implementation Sequence (6 Milestones — 1 Commit per Milestone)

### Milestone 1 — Remove `NotebookLM` References & Update Localization Policy

**Goal:** Make the repository tool-agnostic (remove `NotebookLM` mentions) and explicitly allow offline UI translation bundles in repository rules and packaging metadata.

#### Files to Modify
1. **`src/core/prompts.py`**
   - In `DEFAULT_SUMMARY_PROMPT`, replace `"clean, well-structured Markdown summary ready for importing into NotebookLM."` with `"clean, well-structured Markdown session summary."`.
2. **`src/ui/web/index.html`**
   - In the Transcribe view subtitle (`line ~100`), replace `"Diarized transcripts &amp; structured Markdown notes tailored for NotebookLM"` with `"Diarized transcripts &amp; structured Markdown session notes"`.
3. **`src/ui/web/app.js`**
   - In the Copy Markdown toast (`line ~918`), replace `"Markdown copied to clipboard (ready for NotebookLM)."` with `"Markdown copied to clipboard."`.
4. **`pyproject.toml`**
   - Update `description` to `"Cross-platform desktop app that transcribes, diarizes, and summarizes TTRPG sessions using Google Gemini."`.
   - Remove `"notebooklm"` from `keywords`.
   - Update `[tool.setuptools.package-data]` to:
     ```toml
     [tool.setuptools.package-data]
     "src.ui" = ["web/*", "web/locales/*"]
     ```
5. **`GEMINI.md` & `.agent/rules/project-standards.md`**
   - Update Rule #1 to clarify: source code, symbol names, technical logs, comments, Google-style docstrings, commit messages, repository documentation, and the default UI locale (`src/ui/web/locales/en.json`) MUST remain strictly English; UI translation bundles under `src/ui/web/locales/` (e.g., `it.json`) are permitted.
   - Remove `NotebookLM` mentions from `GEMINI.md` overview and directory comment.
6. **`README.md`, `docs/USAGE.md`, `docs/ARCHITECTURE.md`**
   - Remove all `NotebookLM` references from `README.md` and `docs/ARCHITECTURE.md`.
   - In `docs/USAGE.md`, replace section 6 (*"Previewing Notes & Importing into NotebookLM"*) with a tool-agnostic section (*"Previewing, Editing & Exporting Session Notes"*).
   - Note in PyInstaller packaging sections that `--add-data "src/ui/web;src/ui/web"` (Windows) / `--add-data "src/ui/web:src/ui/web"` (macOS) automatically bundles `src/ui/web/locales/`.
7. *(Optional / Leave Historical Plan Untouched)*: Do **not** rewrite `docs/OPTIMIZATION_PLAN.md` unless desired, as it is a historical completed roadmap.

#### Verification
- Run a case-insensitive repo search for `NotebookLM` excluding `.git/`, `.venv/`, `*.egg-info/`, and `docs/OPTIMIZATION_PLAN.md`; confirm **0** hits in active source, metadata, and docs.
- Confirm `pytest -v`, `ruff check .`, and `mypy src` pass (update any prompt assertion in `tests/test_prompts.py` only if it checks for the word `NotebookLM`).

---

### Milestone 2 — Configuration Extensions, Quality Presets & Desktop Notifications

**Goal:** Persist UI language (`en` / `it`) with first-run OS locale detection, notification/sound preferences, one-click quality presets, and zero-dependency cross-platform desktop notifications.

#### Files to Modify
1. **`src/core/config_manager.py`**
   - Add constants:
     ```python
     SUPPORTED_UI_LANGUAGES: tuple[str, ...] = ("en", "it")

     QUALITY_PRESETS: dict[str, dict[str, Any]] = {
         "balanced": {
             "phase1_thinking_mode": "low",
             "phase2_thinking_mode": "default",
             "enable_chunking": True,
             "chunk_duration_minutes": 60,
             "chunk_overlap_seconds": 60,
             "trim_silence": False,
         },
         "free_tier": {
             "is_free_tier": True,
             "phase1_thinking_mode": "off",
             "phase2_thinking_mode": "low",
             "enable_chunking": True,
             "chunk_duration_minutes": 60,
             "chunk_overlap_seconds": 60,
             "request_delay_seconds": 65,
             "trim_silence": True,
         },
         "max_quality": {
             "phase1_thinking_mode": "default",
             "phase2_thinking_mode": "high",
             "enable_chunking": True,
             "chunk_duration_minutes": 60,
             "chunk_overlap_seconds": 60,
             "trim_silence": False,
         },
     }
     ```
     *Note:* `"balanced"` and `"max_quality"` intentionally do **not** overwrite `is_free_tier` or `request_delay_seconds`, so Paid Tier users switching between Balanced and Max Quality stay on Paid Tier.
   - Add helper `detect_default_ui_language() -> str`:
     - Inspect `locale.getlocale()` (catching `ValueError`/`AttributeError`) and fallback to `os.environ.get("LC_ALL")`, `os.environ.get("LANG")`.
     - Return `"it"` if the normalized locale prefix starts with `"it"`, otherwise `"en"`.
   - Extend `AppConfig`:
     - `ui_language: str = "en"` with field validator normalizing to `"it"` or `"en"` (defaulting unknown values to `"en"`).
     - `notify_on_complete: bool = True`
     - `sound_on_complete: bool = True`
   - In `ConfigManager.load()`:
     - Call `detect_default_ui_language()` **only** when `not self.config_path.exists()`, returning `AppConfig(api_key=env_key, ui_language=detect_default_ui_language())`. Existing configs preserve their saved `ui_language` (or Pydantic default `"en"` for legacy files missing the key).

2. **`src/core/os_utils.py`**
   - Add `send_desktop_notification(title: str, message: str) -> bool`:
     - **Zero external dependencies**, non-blocking, **injection-safe** (always pass argv lists to `subprocess.Popen`, never `shell=True`; strip control characters and escape quotes/backticks/XML as appropriate).
     - **Fail-safe:** wrap execution in `try/except (OSError, Exception)`, log at `debug`, and return `False` without raising.
     - Platform implementations:
       - **Windows (`sys.platform.startswith("win")`):** launch `powershell` with `creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)` and a short PowerShell script passing title/message via environment variables (or XML-escaped strings) to `Windows.UI.Notifications.ToastNotificationManager` (with fallback no-op if unavailable). Avoid string interpolation of untrusted text directly inside PowerShell code—read from `$env:DND_SCRIBE_TITLE` and `$env:DND_SCRIBE_MSG` in the `env` dict passed to `subprocess.Popen` to guarantee zero script injection.
       - **macOS (`sys.platform == "darwin"`):** `subprocess.Popen(["osascript", "-e", "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv)\nend run", "--", safe_title, safe_message])`.
       - **Linux / other:** check `shutil.which("notify-send")`; if found, run `subprocess.Popen([notify_bin, "--", safe_title, safe_message])`; else return `False`.

3. **`src/ui/bridge.py`**
   - Include `ui_language`, `notify_on_complete`, `sound_on_complete` in `_serialize_config_state()`.
   - Update `save_settings(payload)` to also accept optional `ui_language`, `notify_on_complete`, `sound_on_complete`.
   - Add public bridge methods:
     - `set_ui_language(self, language: str) -> dict[str, Any]` — validates `"en"` / `"it"`, persists immediately.
     - `set_notifications(self, notify_on_complete: bool, sound_on_complete: bool) -> dict[str, Any]` — persists both booleans immediately.
     - `apply_quality_preset(self, preset_id: str) -> dict[str, Any]` — validates `preset_id in QUALITY_PRESETS`, applies fields to `AppConfig`, persists atomically, refreshes pre-flight if an input is selected, and returns `{"ok": True, "preset_id": preset_id, "state": self._serialize_config_state()}`.
   - In `_execute_background_task(...)`:
     - Include `"sound_on_complete": self._config.sound_on_complete` in the `run_finished` event payload.
     - If `self._config.notify_on_complete` and `not summary.cancelled` and `(summary.processed > 0 or summary.failed > 0)`, call `send_desktop_notification(title, body)` with concise English or Italian copy based on `self._config.ui_language`.

#### Tests & Docs
- Extend `tests/test_config_manager.py`: `detect_default_ui_language()`, first-run default vs. existing config preservation, `ui_language` normalization, notification fields, and `QUALITY_PRESETS` validation.
- Add `tests/test_os_utils.py`: mock `subprocess.Popen` and `shutil.which` across Windows, macOS, Linux, and failure fallback (must return `False` without raising).
- Extend `tests/test_ui_bridge.py`: test `set_ui_language`, `set_notifications`, `apply_quality_preset` (verifying `"balanced"` / `"max_quality"` preserve Paid Tier), and completion notification trigger.
- Sync `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`.

---

### Milestone 3 — Notes Tools (`src/core/notes_tools.py`): Section Splitting, Quick Fix Find & Replace & Assisted Glossary Enrichment

**Goal:** Enable `Summary | Transcript | Full` tabs, separate Copy Recap, in-place atomic Find & Replace for mis-transcribed proper nouns, and 100% offline glossary term suggestions.

#### New Module: `src/core/notes_tools.py`
- Reuse `_TRANSCRIPT_HEADING_PATTERN` from `src/core/prompts.py` (or expose a public `TRANSCRIPT_HEADING_PATTERN` alias in `src/core/prompts.py`) and `_write_text_atomically()` (move or import cleanly from a shared helper or `src/core/pipeline.py`—avoid circular imports; if needed, keep a small `_write_text_atomically` helper inside `notes_tools.py` or `os_utils.py`).
- Pydantic models:
  - `NotesSections(BaseModel)`: `summary_markdown: str = ""`, `transcript_markdown: str = ""`, `full_markdown: str = ""`.
  - `ReplaceResult(BaseModel)`: `replacements: int`, `content: str`, `sections: NotesSections`.
- Public functions:
  - `split_notes_sections(markdown_text: str) -> NotesSections`:
    - Search for `TRANSCRIPT_HEADING_PATTERN`.
    - When found: `summary_markdown = markdown_text[:match.start()].strip()`, `transcript_markdown = markdown_text[match.end():].strip()`, `full_markdown = markdown_text`.
    - When not found: `summary_markdown = markdown_text.strip()`, `transcript_markdown = ""`, `full_markdown = markdown_text`.
  - `_build_search_pattern(find_text: str, *, case_sensitive: bool, whole_word: bool) -> re.Pattern[str]`:
    - Escape via `re.escape(find_text)`.
    - If `whole_word`, wrap with `rf"(?<!\w){escaped}(?!\w)"` (Unicode-safe word boundary that handles accented Italian names like `Niccolò` or `Éowyn` better than naive `\b` when punctuation/spaces vary).
    - Apply `0 if case_sensitive else re.IGNORECASE`.
  - `count_note_matches(text: str, find_text: str, *, case_sensitive: bool = False, whole_word: bool = False) -> int`:
    - Return `0` if `not find_text`.
    - Return `len(pattern.findall(text))`.
  - `replace_in_notes_file(notes_path: Path, find_text: str, replace_text: str, *, case_sensitive: bool = False, whole_word: bool = False) -> ReplaceResult`:
    - Validate `notes_path.is_file()` (raise `DnDScribeError` if missing) and `find_text != ""` (raise `DnDScribeError` or return 0 replacements cleanly—prefer returning `ReplaceResult(replacements=0, ...)` if `find_text` is empty after checking file exists).
    - Read UTF-8 text, run `pattern.subn(lambda _: replace_text, content)` (lambda prevents regex backreference interpretation of `replace_text`).
    - If `count > 0`, write atomically via same-directory temp file + `os.replace`.
    - Return `ReplaceResult(replacements=count, content=updated, sections=split_notes_sections(updated))`.
  - `extract_glossary_suggestions(summary_markdown: str, existing_glossary: str = "", party_members: Sequence[PartyMemberLike] = ()) -> list[str]`:
    - Deterministic, offline, **zero API calls**.
    - Target subsections matching English & Italian keywords (case-insensitive):
      - NPCs: `npc`, `npcs`, `png`, `personaggi`, `characters encountered`
      - Locations: `location`, `locations`, `luoghi`, `places`, `posti`
      - Factions / Deities / Organizations: `faction`, `fazioni`, `deit`, `divinit`, `organization`, `organizzazion`, `gild`
    - Also allow scanning bold lead-in items (`^\s*[-*]\s+\*\*([^*:\n]+?)\*\*`) within those subsections.
    - Clean each candidate: strip trailing `:` / `-`, strip parenthetical descriptions `(...)`, trim whitespace, reject strings shorter than `2` or longer than `45` chars, reject strings with more than `4` words, reject generic labels (e.g., `none`, `nessuno`, `n/a`, `unknown`, `sconosciuto`, `summary`, `riassunto`, `notes`, `note`, `chronological`, `loot`, `rewards`, `quests`, `clues`, `mysteries`, `oggetti`, `tesori`, `missioni`, `indizi`, `luoghi`, `personaggi`).
    - Build a case-folded exclusion set from:
      - existing glossary entries (split on newlines, commas, semicolons)
      - every `member.player_name` and `member.character_name` in `party_members`
    - Preserve original casing and order of first appearance, deduplicate case-insensitively, cap at `20` items.
  - `merge_glossary_terms(existing_glossary: str, new_terms: Sequence[str]) -> str`:
    - Parse existing terms (preserving existing separator style: newline-separated if `"\n"` appears in `existing_glossary`, otherwise comma-space `", "`; if empty, use `", "`).
    - Append only non-empty terms not already present (case-insensitive comparison).
    - Return trimmed merged string.

#### Bridge Updates (`src/ui/bridge.py`)
- Update `read_notes_file(path_str)`:
  - Include `summary_markdown`, `transcript_markdown`, and `glossary_suggestions` (computed against active glossary and active party members).
- Add `replace_in_notes(self, notes_path_str: str, find_text: str, replace_text: str, case_sensitive: bool = False, whole_word: bool = False) -> dict[str, Any]`:
  - Refuses while `self._is_running` is `True`.
  - Calls `replace_in_notes_file(...)` and returns `{"ok": True, "path": ..., "replacements": ..., "content": ..., "summary_markdown": ..., "transcript_markdown": ..., "glossary_suggestions": ...}`.
- Add `add_glossary_terms(self, terms: list[str]) -> dict[str, Any]`:
  - Calls `merge_glossary_terms(current_glossary, terms)`, persists to `working_glossary` and active preset (reusing `_update_active_preset`), returns `{"ok": True, "glossary": merged}`.

#### Tests & Docs
- Create `tests/test_notes_tools.py`:
  - Section splitting (normal EN/IT headings, missing transcript heading, empty string).
  - `count_note_matches` & `replace_in_notes_file` (case-insensitive vs. case-sensitive, whole-word with accented characters, backslash safety in `replace_text`, zero matches does not rewrite file, atomic rewrite verified).
  - `extract_glossary_suggestions` (EN & IT subsections, excludes existing glossary & party names, strips parentheticals, rejects generic headings, enforces 20-item cap).
  - `merge_glossary_terms` (empty glossary, comma style preservation, newline style preservation, deduplication).
- Extend `tests/test_ui_bridge.py`: test enriched `read_notes_file`, `replace_in_notes` (including running guard), and `add_glossary_terms` updating both working glossary and active preset.
- Sync `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`.

---

### Milestone 4 — Paid Tier Indicative Cost Estimation & Checkpoint Visibility/Management

**Goal:** Show indicative USD cost estimates on Paid Tier (pre-flight & post-run, strictly hidden on Free Tier) and surface existing chunk checkpoints in Pre-Flight with a one-click discard/restart option.

#### New Module: `src/core/pricing.py`
- Pydantic models:
  - `ModelPricing(BaseModel)`: `audio_input_per_m: float`, `text_input_per_m: float`, `output_per_m: float`, `cached_input_per_m: float`, `tier_label: str`.
  - `CostEstimate(BaseModel)`: `estimated_usd: float`, `is_approximate: bool = True`, `pricing_tier: str`, `breakdown: dict[str, float] = Field(default_factory=dict)`.
- Maintain a clear, well-documented module-level pricing table keyed by Gemini model family substring checks (easy to update when Google adjusts prices):
  - Check order (most specific first): `"flash-lite"` / `"lite"`, `"flash"`, `"pro"`, fallback default (`"standard"` conservative mid-tier estimate).
  - Document in module docstring and table comment that rates are **indicative public USD per 1M tokens** estimates, not live billing quotes.
- Public functions:
  - `resolve_model_pricing(model_id: str) -> tuple[ModelPricing, bool]` (returns pricing + `is_fallback_match`).
  - `estimate_preflight_cost(pending_items: Sequence[tuple[float, int]], *, model_id: str, summary_model_id: str = "", is_free_tier: bool = True) -> CostEstimate | None`:
    - Return `None` immediately when `is_free_tier` is `True` or there are no pending items with known durations.
    - Each tuple is `(duration_seconds, estimated_chunks)`.
    - Phase 1 input tokens: `duration_seconds * 32 + estimated_chunks * 2_500`.
    - Phase 1 output tokens (heuristic): `duration_seconds * 3.5` (clean diarized Markdown dialogue estimate) plus a modest thinking overhead ratio (~15% for `"low"` or ~30% for default—keep a simple documented constant like `ESTIMATED_TRANSCRIPT_OUTPUT_TOKENS_PER_SECOND = 4.0`).
    - Phase 2 (using `summary_model_id or model_id`): text input = estimated transcript output tokens + `2_500`, text output = `2_000` tokens per session.
    - Return `CostEstimate` with `estimated_usd` rounded to 4 decimals and `breakdown={"phase1_input": ..., "phase1_output": ..., "phase2_input": ..., "phase2_output": ...}`.
  - `estimate_actual_cost(usage: TokenUsage, *, model_id: str, is_free_tier: bool = True) -> CostEstimate | None`:
    - Return `None` immediately when `is_free_tier` is `True` or `usage.total_tokens <= 0`.
    - Compute uncached prompt tokens = `max(0, usage.prompt_tokens - usage.cached_tokens)`.
    - Output billable tokens = `usage.candidates_tokens + usage.thoughts_tokens`.
    - Treat `prompt_tokens` using `audio_input_per_m` conservatively (or a documented blended ratio when Phase 1 + Phase 2 totals are aggregated), keeping `is_approximate=True` so UI clearly marks it `~$X.XX (est.)`.
    - Return `CostEstimate` rounded to 4 decimals with `breakdown`.

#### Pipeline Checkpoint Helpers (`src/core/pipeline.py`)
- Add Pydantic model:
  ```python
  class CheckpointStatus(BaseModel):
      """Lightweight summary of a saved chunk checkpoint for UI display."""

      fingerprint: str
      source_name: str
      completed_chunks: int
      total_chunks: int
      completed_indices: list[int] = Field(default_factory=list)
  ```
- Add public functions reusing `_compute_session_fingerprint` and default cache dir `Path(platformdirs.user_cache_dir(APP_NAME, appauthor=False)) / "checkpoints"`:
  - `default_checkpoint_dir() -> Path`
  - `inspect_checkpoint(audio_path: Path, *, model: str, chunking: ChunkingConfig, output_language: str, trim_silence: bool = False, checkpoint_dir: Path | None = None) -> CheckpointStatus | None`:
    - Compute fingerprint; if `<dir>/<fingerprint>.json` exists and parses cleanly into `SessionCheckpoint` with matching fingerprint and non-empty `entries`, return `CheckpointStatus`. Else return `None`.
  - `discard_checkpoint(audio_path: Path, *, model: str, chunking: ChunkingConfig, output_language: str, trim_silence: bool = False, checkpoint_dir: Path | None = None) -> bool`:
    - Compute fingerprint; unlink `<dir>/<fingerprint>.json` if present and return `True`, else `False`.

#### Pre-Flight Updates (`src/core/preflight.py`)
- Extend `PreflightFileItem`:
  - `checkpoint: CheckpointStatus | None = None`
- Extend `PreflightReport`:
  - `warning_codes: list[str] = Field(default_factory=list)` (structured keys for i18n: `"exceeds_model_context"`, `"exceeds_free_tier_tpm"`)
  - `estimated_cost: CostEstimate | None = None`
  - Keep existing `warnings: list[str]` populated for backwards compatibility.
- Extend `inspect_input_target(...)` with **optional backwards-compatible keyword arguments**:
  - `output_language: str = "auto"`
  - `trim_silence: bool = False`
  - `summary_model_id: str = ""`
  - `checkpoint_dir: Path | None = None`
- Inside `inspect_input_target(...)`:
  - For each non-skipped file where `chunking is not None and chunking.enabled and est_chunks > 1 and model_id`, call `inspect_checkpoint(...)` and attach to `PreflightFileItem.checkpoint`.
  - Compute `estimated_cost = estimate_preflight_cost(...)` when `chunking is not None and not chunking.is_free_tier`.

#### Bridge Updates (`src/ui/bridge.py`)
- Track `self._output_costs: dict[str, dict[str, Any]] = {}`.
- In `refresh_preflight()`, pass `output_language=self._config.output_language`, `trim_silence=self._config.trim_silence`, and `summary_model_id=self._config.summary_model` into `inspect_input_target(...)`.
- Add `discard_checkpoint(self, audio_path_str: str) -> dict[str, Any]`:
  - Refuse while `self._is_running`.
  - Call `discard_checkpoint(...)` using active model/chunking/language/trim_silence settings.
  - Refresh pre-flight and return `{"ok": True, "deleted": deleted, "preflight": refreshed.get("preflight")}`.
- Compute `output_costs` using `estimate_actual_cost(...)` inside `_execute_background_task` (only on Paid Tier) and include `"output_costs"` in `_serialize_config_state()`, `run_finished`, and `"estimated_cost"` in `read_notes_file()`.

#### Tests & Docs
- Create `tests/test_pricing.py`: Free Tier returns `None`, family resolution (`flash-lite`, `flash`, `pro`, fallback), pre-flight cost scaling with duration/chunks, actual cost accounting with cached and thinking tokens.
- Extend `tests/test_pipeline.py`: `inspect_checkpoint()` and `discard_checkpoint()` round-trip and corrupted-file tolerance.
- Extend `tests/test_preflight.py`: `warning_codes`, Paid Tier `estimated_cost`, Free Tier `estimated_cost is None`, and attached `checkpoint` status.
- Extend `tests/test_ui_bridge.py`: `discard_checkpoint()` endpoint, `output_costs` hidden on Free Tier and populated on Paid Tier.
- Sync `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`.

---

### Milestone 5 — Native Drag & Drop & Unified Auto-Detect Input Selection

**Goal:** Allow dropping an audio file or session folder directly anywhere on the app window, automatically detecting file vs. folder mode while keeping explicit Browse buttons working through the same validated path.

#### Files to Modify
1. **`src/ui/bridge.py`**
   - Add `select_input_path(self, path_str: str, *, emit_event: bool = False) -> dict[str, Any]`:
     - Guard: if `self._is_running`, return `{"ok": False, "error_code": "run_in_progress", "error": "Cannot change input while a transcription is running."}`.
     - Validate `path_str` is non-empty and `Path(path_str).exists()`; if not, return `{"ok": False, "error_code": "path_not_found", "error": ...}` (and emit `input_error` when `emit_event=True`).
     - Auto-detect mode:
       - If `chosen.is_dir()`: `normalized = "folder"`.
       - Else if `chosen.is_file()`: validate `chosen.suffix.lower() in SUPPORTED_AUDIO_EXTENSIONS`; if unsupported, return `{"ok": False, "error_code": "unsupported_format", "error": ...}` (and emit `input_error` when `emit_event=True`); else `normalized = "file"`.
     - Update `self._input_mode = normalized`, `self._selected_input_path = chosen`.
     - Persist `last_input_dir = str(chosen.parent if normalized == "file" else chosen)`.
     - Call `self.refresh_preflight()`.
     - For single files, check `existing_notes_path = get_output_markdown_path(chosen)`.
     - Build result payload: `ok`, `cancelled=False`, `input_mode`, `selected_input_path`, `existing_notes_path`, `preflight`, `error`.
     - If `emit_event=True`, call `self._emit_js("input_selected", payload)`.
   - Refactor `browse_input(self, mode: str)` to open the native `pywebview` dialog and delegate the chosen path directly to `self.select_input_path(selection[0], emit_event=False)`.
   - Keep `set_input_mode(mode)` intact for backwards compatibility with existing callers/tests.

2. **`src/ui/app.py`**
   - Import `DOMEventHandler` from `webview.dom`.
   - Attach a `window.events.loaded` callback that registers DOM drag-and-drop listeners on `window.dom.document.events` (guarded safely with `if getattr(window, "dom", None) is None: return`):
     - `dragenter`: `DOMEventHandler(lambda _e: None, prevent_default=True, stop_propagation=True)`
     - `dragover`: `DOMEventHandler(lambda _e: None, prevent_default=True, stop_propagation=True)`
     - `drop`: `DOMEventHandler(_on_drop, prevent_default=True, stop_propagation=True)`
   - `_on_drop(event: dict[str, Any]) -> None`:
     - Safely inspect `event.get("dataTransfer", {}).get("files", [])`.
     - Read `file_entry.get("pywebviewFullPath")` from the first entry (note: `pywebview 6.2.1` populates `pywebviewFullPath` automatically in `webview/util.py`).
     - If present, call `bridge.select_input_path(full_path, emit_event=True)`.
     - If absent (e.g., platform limitation or non-file drop), emit a debug log without crashing.

#### Important Thread-Safety Detail
- `pywebview` invokes DOM event handlers on background threads. Protect `_selected_input_path` / `_input_mode` reads and writes in `DesktopBridge` with a lightweight `threading.RLock()` if needed, and always reject input changes while `_is_running` is `True`.

#### Tests & Docs
- Extend `tests/test_ui_bridge.py`: `select_input_path()` with single file (auto-detects `"file"`), directory (auto-detects `"folder"`), unsupported extension, missing path, running-state rejection, and `emit_event=True` JS payload verification.
- Sync `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md`.

---

### Milestone 6 — Bilingual i18n (`en` / `it`), "Grimoire Moderno" Theme & Complete UX Overhaul

**Goal:** Deliver the complete visual and UX transformation strictly offline using vanilla HTML/CSS/JS inside `src/ui/web/`.

#### 6.1 Offline Localization System
- Create **`src/ui/web/locales/en.json`** and **`src/ui/web/locales/it.json`** with identical key trees covering:
  - `brand.*`, `nav.*`, `sidebar.*`, `theme.*`, `lang.*`
  - `onboarding.*` (3-step setup guide + AI Studio link)
  - `transcribe.*` (header, campaign switcher, hero dropzone, drag-over hint, browse file/folder buttons, batch overwrite toggle)
  - `preflight.*` (summary pills, Paid Tier cost label & disclaimer, warning codes `exceeds_model_context` / `exceeds_free_tier_tpm`, checkpoint resume/discard banner, queue badges)
  - `pipeline.*` (stages, elapsed timer, Start/Cancel, cooldown, collapsible Activity Log toggle, copy/clear logs, completion toasts)
  - `notes.*` (tabs `Summary` / `Transcript` / `Full`, `Copy Recap`, `Copy Full Markdown`, `Regenerate Summary`, `Open File`, `Open Folder`, `Fullscreen`, search placeholder, Quick Fix Find/Replace labels & result toasts, glossary suggestions box & `+ Term` / `Add All`)
  - `roster.*` (presets, player/character/DM labels, glossary card)
  - `settings.*` (`Basic` / `Advanced` sub-tabs, auto-save status badge `"Saving..."` / `"Saved"`, API key, Show/Hide, Load Models, model dropdowns, quality presets `balanced` / `free_tier` / `max_quality`, API plan & privacy notices, notification & sound toggles, thinking modes, silence trimming, chunking fields, 2-phase prompts)
  - `common.*` / `errors.*`
- Create **`src/ui/web/i18n.js`**:
  - Loads `./locales/en.json` and `./locales/it.json` (fallback to embedded minimal English keys if fetch fails in tests).
  - Exposes `window.dndI18n = { load(lang), setLanguage(lang), t(key, params), applyTranslations(root), getLanguage() }`.
  - `t(key, params)` resolves nested dot keys, falls back to English bundle if missing, interpolates `{name}` placeholders cleanly.
  - `applyTranslations()` updates `document.documentElement.lang`, elements with `data-i18n`, `data-i18n-placeholder`, `data-i18n-title`, and `data-i18n-aria-label`.
- Load `i18n.js` before `app.js` in `src/ui/web/index.html`.
- Ensure all dynamic UI strings rendered in `app.js` (toasts, badges, pre-flight warnings via `warning_codes`, stage labels, empty states) route through `t(...)`.

#### 6.2 "Grimoire Moderno" Design System (`src/ui/web/styles.css`)
- **Color tokens:**
  - **Dark (`[data-theme="dark"]`):**
    - `--bg-app: #0d0f14`, `--bg-sidebar: #11141c`, `--bg-surface: #151821`, `--bg-surface-alt: #1c202c`, `--bg-input: #0e1118`, `--bg-log: #0a0c10`
    - `--text-primary: #f2eee6`, `--text-secondary: #a8a296`, `--text-muted: #767168`
    - `--accent: #d8a24a`, `--accent-hover: #e5b462`, `--accent-soft: rgba(216, 162, 74, 0.13)`, `--accent-border: rgba(216, 162, 74, 0.36)`
  - **Light (`[data-theme="light"]` — Soft Parchment):**
    - `--bg-app: #f7f4ec`, `--bg-sidebar: #f2ede0`, `--bg-surface: #fdfbf7`, `--bg-surface-alt: #f0eadc`, `--bg-input: #faf7f0`, `--bg-log: #f4f0e6`
    - `--text-primary: #1f1d1a`, `--text-secondary: #575249`, `--text-muted: #7c7568`
    - `--accent: #9f6318`, `--accent-hover: #834f10`, `--accent-soft: rgba(159, 99, 24, 0.10)`, `--accent-border: rgba(159, 99, 24, 0.34)`
- **Typography (100% offline system stacks):**
  - `--font-serif: "Palatino Linotype", "Book Antiqua", Georgia, Cambria, serif;` (used for `.brand-title`, `.view-header h1`, and `.markdown-preview h1, h2, h3`)
  - `--font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", system-ui, sans-serif;`
  - `--font-mono: "JetBrains Mono", "Cascadia Code", "SFMono-Regular", Consolas, monospace;`
- **Visual refinements & micro-interactions:**
  - Golden dashed glow on `.dropzone.is-dragover` when dragging files over the window.
  - Subtle pulse on active `.step-dot` and smooth shimmer on `.progress-fill` while running.
  - Deterministic **7-color speaker tag palette** (`.speaker-dm` in gold; `.speaker-c0`..`.speaker-c5` harmonious high-contrast colors tuned for both dark and light parchment).
  - Fullscreen notes overlay (`.notes-card.is-fullscreen` fixed inset with escape-key exit).
  - Glossary suggestion chips (`.glossary-chip` with hover accent and check feedback).
  - Search highlight mark (`mark.note-match` / `mark.note-match-active`).
  - **Bug fix:** Replace all 3 occurrences of `var(--rose)` in `app.js` with `var(--danger)`.

#### 6.3 Streamlined Sidebar & 3 Redesigned Views (`index.html`, `app.js`)

1. **Sidebar:**
   - Emblem + `DnD Scribe` serif title + localized subtitle.
   - 3 clean nav items: `Transcribe`, `Party Roster` (with count pill), `Settings`.
   - Bottom utility block:
     - **Clickable API Health Pill** (green dot + `Ready · <short model>` when configured; amber dot + `Setup required` clicking through to Settings when API key or model is missing). Removes noisy raw `API Context` / `Free Tier Split` rows.
     - Compact **`Light | Dark`** theme toggle.
     - Compact **`EN | IT`** UI language switcher.

2. **Transcribe View:**
   - **Guided 3-Step Onboarding Card:** Visible only when `!api_key || !selected_model`. Shows status dots for (1) Enter Gemini API Key (with link to `https://aistudio.google.com/apikey`), (2) Choose Gemini Model, (3) Add Party Roster *(optional)*. Action button jumps directly to Settings or Party Roster.
   - **View Header:** Title + compact right-side quick controls: **Active Campaign Preset** `<select>` (calls `select_preset`, keeping Party Roster synced) and **Output Language** `<select>` (calls `set_output_language`).
   - **Hero Dropzone:** Large, inviting drop target supporting Drag & Drop anywhere on the window with clear visual feedback on drag-over, plus explicit **`Browse Audio File`** and **`Browse Session Folder`** buttons. Once selected, shows the file/folder name, auto-detected mode badge (`Single` / `Batch`), and clear button; shows the **Overwrite existing `*_notes.md`** toggle only in batch mode.
   - **Human-Friendly Pre-Flight Card:**
     - Clean headline summary pills: duration, parts/chunks, pending/skipped, and **indicative USD cost pill** (`~$0.xx est.`, **Paid Tier only**, tooltip explaining it is an approximate estimate).
     - Secondary collapsible or subtle token details text (`<details>` or muted tooltip) so non-technical users aren't overwhelmed by token counts.
     - Localized warning banner driven by `report.warning_codes` with one-click **Enable Chunking** button when applicable.
     - **Checkpoint Resume Banner:** For any file with `item.checkpoint`, display `"Saved progress found: X/Y parts — resuming automatically"` with a **`Start Fresh`** button calling `discard_checkpoint(item.source_path)`.
   - **Clean Execution Card:**
     - `Start Transcription` / `Cancel Run` button, live **elapsed timer** (`MM:SS`), readable current stage badge, 5-step stepper, progress bar, and cooldown countdown banner.
     - **Activity Log `<details>` collapsed by default** (remove `open` attribute) titled *"Technical Details / Activity Log"*, preserving mouse selection, Copy, and Clear buttons.
   - **Completion Web Audio Chime:**
     - On `run_finished`, when `payload.sound_on_complete && !payload.summary.cancelled && payload.summary.processed > 0`, play a soft offline synthesized two-note chime via `AudioContext` (try/catch guarded so silent environments never error).

3. **Enhanced Notes Reader (inside Transcribe View):**
   - Header: filename, clean token badge + indicative Paid Tier cost badge (kept strictly out of the saved `.md` file).
   - Actions toolbar: **`Copy Recap`** (copies `summary_markdown`), **`Copy Markdown`** (copies `full_markdown`), **`Regenerate Summary`**, **`Open File`**, **`Open Folder`**, **`Fullscreen`** (supports `Esc` to exit).
   - Batch output file tabs (when `completedOutputs.length > 1`).
   - Section tabs: **`Summary`** (default when present) | **`Transcript`** | **`Full`**.
   - **In-Notes Search & Quick Fix Bar:** Compact inline search input (highlights matches inside `.markdown-preview`, shows `N matches`, prev/next navigation) + collapsible **Quick Fix (Find & Replace)** panel (`Find`, `Replace with`, `Case sensitive`, `Whole word`, live match count, **`Replace & Save`** calling `replace_in_notes` and refreshing preview/sections/glossary suggestions).
   - **Extended Safe Markdown Renderer (`renderSafeMarkdown`):**
     - Escape HTML first (XSS-safe), then render `#`/`##`/`###`, `ul`, `ol`, `blockquote`, pipe `table`, `hr`, inline `` `code` ``, `**bold**`, `*italic*`.
     - Color-code speaker tags (`**[Player / Char]:**` and `**[Player - DM]:**`) deterministically using the 7-color palette (gold for DM; stable hash index for other speakers).
   - **Assisted Campaign Glossary Card (below reader when `glossary_suggestions.length > 0`):**
     - Compact non-intrusive row showing suggested NPCs/locations as clickable `+ Name` chips plus an **`Add All`** button. Clicking adds the term(s) via `add_glossary_terms`, updates the active preset/working glossary, and removes the added chips with a toast confirmation.

4. **Settings View (`Basic` vs. `Advanced` + Auto-Save):**
   - Header with title, subtitle, and subtle **Auto-Save Status Indicator** (`Saved` / `Saving...` / error toast). **No manual Save Settings button.**
   - Sub-tab switcher: **`Basic`** (default) | **`Advanced`**.
   - **Basic Tab:**
     - Gemini API Key (masked, Show/Hide, link to Google AI Studio, explicit **`Load Models`** button; pressing `Enter` also triggers load).
     - API Plan (`Free Tier` / `Paid Tier` segmented control with localized privacy notice banner).
     - Primary Gemini Model (4+) dropdown.
     - **3 Quick Quality Presets** cards/buttons: *Balanced (Recommended)*, *Economy / Free Tier*, *Maximum Quality* (calling `apply_quality_preset`).
     - UI Language (`English` / `Italiano`) & Default Output Language dropdowns.
     - Completion Alerts: *Desktop notification when finished* & *Gentle chime sound when finished*.
   - **Advanced Tab:**
     - Phase 2 Summary Model (Optional) dropdown.
     - *Show preview & dated models* toggle.
     - Phase 1 & Phase 2 Thinking selectors.
     - *Trim long silences (> 2.5s)* toggle with concise explanation.
     - Chunking toggle + `Chunk (min)`, `Overlap (sec)`, `Cooldown (sec)` numeric inputs.
     - 2-Phase Custom Prompt editors with **`Reset to Default`** buttons (auto-save on debounced edit or reset).
   - **Auto-Save Guardrail:**
     - Immediate save on toggles, selects, segmented controls, and presets.
     - 400ms debounced save on text inputs, number inputs, and prompt textareas.
     - **Never** trigger `refresh_models` automatically on every keystroke while typing the API key; only save the key value (debounced) and call `refresh_models` on explicit **Load Models**, pressing `Enter`, or startup when a key is already persisted.

#### Tests & Docs
- Smoke-check JS syntax if Node is available (`node --check src/ui/web/app.js src/ui/web/i18n.js`).
- Validate both `en.json` and `it.json` parse as valid JSON and share the exact same key set (can add a lightweight `pytest` test in `tests/test_i18n.py` verifying parity between `en.json` and `it.json`!).
- Update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md` to document all new UI/UX features, `src/ui/web/locales/`, `src/ui/web/i18n.js`, `src/core/notes_tools.py`, and `src/core/pricing.py`.

---

## 5. Pitfalls & Implementation Guardrails

1. **`pywebview` Static Asset Packaging:** `locales/en.json` and `locales/it.json` are fetched relative to `index.html` over `http_server=True`. Both `pyproject.toml` `package-data` (`"src.ui" = ["web/*", "web/locales/*"]`) and PyInstaller `--add-data` must include `src/ui/web/locales/`.
2. **Thread Safety on Drag & Drop:** `DOMEventHandler` callbacks run on separate threads. Guard `DesktopBridge` input state updates cleanly and refuse selection changes while a transcription is active.
3. **Backwards-Compatible Function Signatures:** Keep all new parameters on `inspect_input_target(...)` optional with sensible defaults so existing tests continue passing without breaking.
4. **Clean `*_notes.md` Guarantee:** Never write token telemetry, USD cost estimates, UI metadata, or glossary suggestions into the generated `*_notes.md` file.
5. **External Link Handling:** Links to Google AI Studio inside the WebView should open cleanly in the user's default system browser rather than navigating the app shell away from `index.html` (use `target="_blank"` or a safe bridge helper if needed in WebView2/WebKit).
6. **Existing CSS Variable Bug:** Fix `var(--rose)` -> `var(--danger)` in `src/ui/web/app.js` during Milestone 6.
7. **Safe Regex Replacement:** Always use `re.escape(find_text)` and `lambda _: replace_text` inside `replace_in_notes_file()` so user-entered backslashes or regex metacharacters never break or corrupt notes.

---

## 6. End-to-End Verification Checklist

### Automated Quality Gates
```bash
pytest -v
ruff check .
mypy src
```

### Manual Desktop Smoke Test (After Milestone 6)
- [ ] First run (empty config dir): OS locale auto-detects `en` or `it`; 3-step onboarding card appears.
- [ ] Switch `EN | IT` in sidebar: entire UI (including pre-flight warnings, tabs, placeholders, toasts) switches instantaneously without reload.
- [ ] Switch `Light | Dark`: "Grimoire Moderno" warm obsidian/gold and soft parchment/bronze palettes look crisp and legible.
- [ ] Drag & Drop a single audio file and then a folder onto the window: mode auto-detects cleanly and updates Pre-Flight; unsupported file shows localized toast error.
- [ ] Settings auto-save: changing toggles, dropdowns, presets, or text fields persists across app restart without a manual Save button; typing an API key does not spam API calls.
- [ ] Free Tier vs. Paid Tier: cost estimate pill (`~$0.xx`) appears **only** on Paid Tier and disappears on Free Tier.
- [ ] Checkpoint banner: interrupting a multi-chunk run (or placing a valid test checkpoint JSON) shows saved `X/Y` parts in Pre-Flight; clicking *Start Fresh* removes it.
- [ ] Notes Reader: `Summary | Transcript | Full` tabs work, speakers are color-coded, `Copy Recap` copies only summary, `Copy Markdown` copies full file, Fullscreen toggles and exits with `Esc`.
- [ ] Quick Fix: Find & Replace updates occurrence count, respects case/whole-word options, rewrites `*_notes.md` atomically, and preserves unrelated text.
- [ ] Assisted Glossary: candidate NPC/location chips appear from summary, clicking `+ Term` adds to active campaign glossary and persists.
- [ ] Completion Alert: finishing a run triggers desktop notification (when enabled) and gentle chime (when enabled).
- [ ] Zero `NotebookLM` references remain in UI, default prompts, package metadata, or active docs.
