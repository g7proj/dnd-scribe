# DnD Scribe — User Guide

> Step-by-step guide to configuring DnD Scribe, inspecting sessions with Pre-Flight checks, transcribing recordings, and reviewing or exporting clean Markdown session notes.

---

## Table of Contents

1. [Obtaining & Configuring a Gemini API Key](#1-obtaining--configuring-a-gemini-api-key)
2. [Selecting a Gemini Model](#2-selecting-a-gemini-model)
3. [Configuring the Party Roster & Campaign Presets](#3-configuring-the-party-roster--campaign-presets)
4. [Single-File vs. Batch Folder Workflow](#4-single-file-vs-batch-folder-workflow)
5. [Free Tier Chunking, Output Language & Custom Prompt](#5-free-tier-chunking-output-language--custom-prompt)
6. [Previewing, Editing & Exporting Session Notes](#6-previewing-editing--exporting-session-notes)
7. [Troubleshooting](#7-troubleshooting)

---

## 1. Obtaining & Configuring a Gemini API Key

1. Sign in to [Google AI Studio](https://aistudio.google.com/) with your Google account.
2. Navigate to **Get API key** and select **Create API key**.
3. Open **DnD Scribe** and click **Settings** in the left navigation sidebar.
4. Paste your key into the **Gemini API Key** field (masked by default) and press **Enter** or click **Load Models**, then click **Save Settings**.

> [!IMPORTANT]
> Your API key is stored locally inside your OS user configuration directory (managed by `platformdirs`) and is never logged or shared externally beyond official Google Gemini API requests. Keep your key private and avoid sharing screenshots with the **Show** toggle enabled.

---

## 2. Selecting a Gemini Model

1. Once an API key is entered in **Settings**, click **Load Models** (or press **Enter** inside the API key field).
2. DnD Scribe queries `client.models.list()` and filters the **Gemini Model (4+)** dropdown to transcription-capable **Gemini 4+** models, showing each model's live API `input_token_limit` and `output_token_limit`.
3. By default, preview, experimental, and dated snapshot builds are hidden. Enable **Show preview & dated models** below the dropdown if you want to test preview or pinned snapshot releases.
4. If you clicked **Save Settings** before selecting a model, DnD Scribe loads models and keeps you on Settings so you can choose your preferred model and click **Save Settings** to confirm.

---

## 3. Configuring the Party Roster & Campaign Presets

Open **Party Roster** in the left navigation sidebar:

1. Click **+ Add Participant** at the bottom of the participant list to add rows for each person at the table:
   - **Player Name:** The real-world speaker's name (e.g., `Gianluca`, `Denis`).
   - **Character Name:** Their in-game PC name (e.g., `Resner`, `Speranza`). When **DM** is checked, this field automatically switches to `Dungeon Master`.
   - **DM:** Check this box for the Game Master / Dungeon Master.
2. Optionally fill in **Campaign Glossary / Canonical Names** (recurring NPCs, deities, locations) to prevent phonetic spelling drift across chunks.
3. Your working roster and glossary edits are saved automatically.
4. **Campaign Presets:**
   - Enter a campaign name (e.g., `Curse of Strahd`) and click **Save Preset** to store both the roster and glossary as a named preset.
   - Use the **Campaign Preset** dropdown to switch between campaigns, or click **Delete** to remove a preset.

---

## 4. Single-File vs. Batch Folder Workflow

In the **Transcribe** view, choose **Single File** or **Batch Folder** (supported formats: `.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`), or drop an audio file or session folder directly onto the application window to auto-detect single-file vs. batch-folder mode through the same validated Pre-Flight flow (the visual drag-over hero dropzone glow is wired in Milestone 6).

### Pre-Flight Queue & Live Gemini API Token Check
As soon as you pick a file or folder, the **Pre-Flight Queue & Token Estimate** card displays:
- Your active Gemini model's live API `input_token_limit` and `output_token_limit`
- Counts of **Pending**, **Skipped**, **Est. Calls**, and **Total Audio** duration
- Each recording's duration, estimated tokens per request, chunk count (when enabled), and status pill (`Ready`, `Skip (_notes.md)`, or `Split Recommended`)
- An actionable warning banner with a one-click **Enable Free Tier Mode** button whenever an audio file exceeds `250K` tokens or your selected model's API input limit
- On **Paid Tier** only, indicative USD cost estimates (`src/core/pricing.py`, pre-flight and post-run via `DesktopBridge`) marked as approximate estimates; cost estimates are strictly hidden on **Free Tier** and are never written into `*_notes.md`
- Automatic detection of saved partial chunk checkpoints in multi-chunk sessions (`CheckpointStatus`) plus backend support to discard a checkpoint and start fresh (UI cost badges and *Start Fresh* controls are wired in Milestone 6)

### Batch Overwrite Option
- In **Batch Folder** mode, files with an existing `<stem>_notes.md` are skipped automatically by default.
- Enable **Overwrite existing `*_notes.md` files in batch folder** if you want to regenerate notes (for example, after switching models or Output Language).

### Real-Time Execution
Click **Start Transcription** to run the non-blocking pipeline. Track progress across the 5-step stepper (**Convert** -> **Split** -> **Upload** -> **Transcribe** -> **Save**), cooldown countdown banner (when chunking), and collapsible **Activity Log** (where per-chunk, Phase 2, and session-total token counts are logged and log lines can be selected with the mouse or copied with **Copy**). A compact token summary badge also appears in the **Generated Session Notes** header while keeping the saved `*_notes.md` file clean and portable. When a recording already has a generated `*_notes.md` file, selecting it loads the notes preview automatically and lets you click **Regenerate Summary** to re-run only Phase 2 (for instance after editing the summary prompt, glossary, Output Language, or Phase 2 model) without re-uploading audio. You can also switch between **Light** and **Dark** appearance themes from the bottom of the left sidebar. Click **Cancel Run** at any time to abort safely while cleaning up remote and temporary files.

---

## 5. Free Tier Chunking, Output Language & Custom Prompt

### Output Language
- Select **Output Language** directly in the top-right of the **Transcribe** view (or in **Settings**):
  - **Auto (Match Audio Language)** writes headings and notes in the primary language spoken in the recording.
  - Or pick **English**, **Italian**, **Spanish**, **French**, **German**, or **Portuguese** to force the output language while keeping spoken dialogue natural.

### API Plan (Free Tier vs. Paid Tier) & Long Audio Chunking
Open **Settings** -> **Free Tier / Long Audio Chunking**:
1. Choose your **API Plan**:
   - **Free Tier:** Enables the configurable **Cooldown (sec)** (default `65s`) between chunks, before Phase 2 summary generation, and between batch files so rolling 1-minute TPM/RPM windows reset cleanly. Note the in-app **Privacy Notice**: under Google's Free Tier terms, uploaded audio and prompts may be used by Google to train models.
   - **Paid Tier:** Disables the inter-chunk cooldown (`0s`, chunks run back-to-back), pipelines upload + processing polling for the next chunk in the background while Gemini transcribes the current chunk (preserving full overlap continuity), and still keeps automatic backoff retries for unexpected `429` or `503` responses. According to Google's API terms, Paid Tier prompts and audio are not used to train models.
2. Keep **Split long audio into chunks** enabled (default on all plans):
   - **Why keep 60-minute chunking on Paid Tier?** Splitting multi-hour sessions into `60`-minute silence-aligned segments prevents context compression and hallucinations, improving speaker diarization accuracy even when rate limits are not a concern.
   - **Chunk (min):** `60` — Recordings shorter than this run Phase 1 in a single pass.
   - **Overlap (sec):** `60` — Leads each subsequent chunk with 60 seconds of prior audio for speaker continuity without duplicating dialogue (even across off-topic breaks).
   - **Trim long silences (> 2.5s) before uploading (Optional):** Trims dead pauses (bathroom breaks, rule lookups) with a conservative RMS filter (`-42dB`, preserving `0.75s` margins) during mono MP3 conversion and logs the saved audio duration and estimated audio tokens.
3. DnD Scribe aligns cuts to natural pauses (`silencedetect`), runs Phase 1 across all chunks with local checkpoints (so daily RPD limits or interruptions resume cleanly), and then executes Phase 2 to produce one unified `## 1. Structured Session Summary` followed by one continuous `## 2. Cleaned Diarized Transcript`.

### Thinking Optimization & Split Phase 2 Model (Cost & Quality)
In **Settings**, you can independently tune models and reasoning for each phase:
- **Phase 2 Summary Model (Optional):** Keep `"Same as Phase 1 model"` or pick a higher-reasoning model specifically for the low-cost text-only Phase 2 summary call while keeping audio transcription on a fast/economical model.
- **Phase 1 Thinking (Audio):** Defaults to **Low (Recommended)**, keeping reasoning token costs low while improving speaker diarization and name consistency over zero thinking. You can also select **Off / Minimal (Lowest cost)** (`thinking_budget=0` with automatic fallback if a model requires `MINIMAL`/`LOW`) or **Model Default**.
- **Phase 2 Thinking (Summary):** Defaults to **Model Default** (or choose **High Reasoning**, **Low**, or **Off / Minimal**) for the single global summary call.

### Quality Presets, UI Language & Completion Alerts (Config / Backend)
DnD Scribe's configuration and desktop bridge now support:
- **UI Language (`ui_language`):** `"en"` or `"it"`, auto-detected from the OS locale on first launch when no `config.json` exists yet.
- **Quality Presets (`balanced`, `free_tier`, `max_quality`):** Predefined combinations of thinking modes, chunking defaults, and silence trimming (`balanced` and `max_quality` preserve your active Free/Paid API plan).
- **Completion Alerts (`notify_on_complete`, `sound_on_complete`):** Cross-platform OS desktop notifications (Windows toast, macOS Notification Center, Linux `notify-send`) fired on non-cancelled run completion, plus persisted chime preference (UI toggles and controls are introduced in Milestone 6).

### Customizing the 2-Phase Prompts
1. In **Settings**, expand **Advanced Prompts (2-Phase Pipeline)**.
2. Customize either prompt independently while keeping `{party_info}` and `{output_language}` placeholders:
   - **1. Chunk Diarization Prompt:** Used in Phase 1 on each audio segment (instructed to output *only* the cleaned, diarized transcript without intermediate summaries).
   - **2. Final Summary Prompt:** Used in Phase 2 in a single text-only call over the full merged transcript to generate `## 1. Structured Session Summary`.
3. Click **Reset to Default** on either prompt at any time, then **Save Settings**.

---

## 6. Previewing, Editing & Exporting Session Notes

Once transcription finishes, the **Generated Session Notes** card displays your Markdown notes directly in the app (with tab switching for batch runs) plus quick actions:
- **Regenerate Summary** — Re-runs only the text-only Phase 2 summary call without re-uploading audio.
- **Copy Markdown** — Copies the entire file to your clipboard so you can paste it wherever you manage campaign notes.
- **Open File** — Opens `<stem>_notes.md` in your default Markdown editor.
- **Open Folder** — Reveals `<stem>_notes.md` in Windows Explorer or macOS Finder.

The generated `<stem>_notes.md` file is standard, portable Markdown containing only your structured summary and cleaned diarized transcript (free of token telemetry or app metadata), so it works smoothly with any note-taking app, wiki, chat tool, or knowledge base.

> [!NOTE]
> Backend notes utilities (summary/transcript section splitting, literal atomic Find & Replace for mis-transcribed names, and offline NPC/location glossary suggestions) are now available in `DesktopBridge`; their dedicated UI tabs, Quick Fix bar, and suggestion chips are wired in Milestone 6.

---

## 7. Troubleshooting

| Issue | Possible Cause | Resolution |
| :--- | :--- | :--- |
| **Authentication Error** | Invalid, expired, or empty `GEMINI_API_KEY`. | Re-enter a valid key from Google AI Studio in **Settings** and click **Save Settings**. |
| **Quota / Rate Limit (`429`)** | Gemini API rate limit or daily quota exceeded. | Enable **Split long audio into chunks (Free Tier mode)** in Settings (`60 min` / `60s` overlap / `65s` cooldown). If a daily RPD quota is hit mid-session, re-run the same file later to resume from the saved checkpoint. |
| **Model Overloaded (`503 UNAVAILABLE`)** | Temporary high-demand spike on the selected Gemini model. | DnD Scribe automatically retries transient `503` / `5xx` errors with backoff (`10s`, `25s`, `45s`). If all retries fail during peak demand, wait a minute or switch to another Gemini 4+ model in **Settings**. |
| **Empty Response / `RECITATION` or `SAFETY` Block** | Published copyrighted podcast triggering `finish_reason=RECITATION`, a safety block, or a model returning empty text with `thinking_budget=0`. | DnD Scribe automatically falls back across thinking modes (`budget=0` -> `MINIMAL` -> `LOW` -> default) on non-policy empty responses and logs the exact `finish_reason`, `block_reason`, and token counts. `RECITATION` typically affects published podcasts (e.g., *The Adventure Zone*) rather than private recordings. |
| **Audio Conversion Failed** | Corrupted audio file or unsupported codec inside container. | Verify the source file plays locally; re-export as `.wav` or `.mp3` and retry. |
| **Batch Skipped All Files** | Every audio file already has a corresponding `*_notes.md`. | Enable **Overwrite existing `*_notes.md` files** in Batch mode or move existing notes files. |
