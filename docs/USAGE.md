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

> [!TIP]
> **Portable Releases:** Download the latest `DnD-Scribe-vX.Y.Z-windows-x64.zip` or `DnD-Scribe-vX.Y.Z-macos-arm64.zip` from [GitHub Releases](https://github.com/g7proj/dnd-scribe/releases), extract it, and launch `DnD Scribe.exe` (Windows) or `DnD Scribe.app` (macOS). Because these builds are unsigned, click **More info** -> **Run anyway** on Windows SmartScreen, or Right-click -> **Open** (or `xattr -cr "DnD Scribe.app"`) on macOS Gatekeeper on first launch.

---

## 1. Obtaining & Configuring a Gemini API Key

1. Sign in to [Google AI Studio](https://aistudio.google.com/) with your Google account.
2. Navigate to **Get API key** and select **Create API key**.
3. Open **DnD Scribe** and click **Settings** in the left navigation sidebar.
4. Paste your key into the **Gemini API Key** field (masked by default; auto-saved locally after a short pause) and press **Enter** or click **Load Models** to fetch available Gemini models.
   - Until both an API key and a Gemini model are configured, a guided **3-step onboarding card** appears at the top of the **Transcribe** view and the sidebar **API Health Pill** shows *Setup required*.
   - Click the Google AI Studio link in the onboarding card or Settings to open it safely in your default system browser.

> [!IMPORTANT]
> Your API key is stored locally inside your OS user configuration directory (managed by `platformdirs`) and is never logged or shared externally beyond official Google Gemini API requests. Keep your key private and avoid sharing screenshots with the **Show** toggle enabled.

---

## 2. Selecting a Gemini Model

1. Once an API key is entered in **Settings**, click **Load Models** (or press **Enter** inside the API key field).
2. DnD Scribe queries `client.models.list()` and filters the **Gemini Model (4+)** dropdown to transcription-capable **Gemini 4+** models, showing each model's live API `input_token_limit` and `output_token_limit`.
3. By default, preview, experimental, and dated snapshot builds are hidden. Enable **Show preview & dated models** below the dropdown if you want to test preview or pinned snapshot releases.
4. Choosing a model saves automatically — there is no manual **Save Settings** button. Use the **Saved / Saving...** indicator in the Settings header to confirm persistence.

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

In the **Transcribe** view, drag and drop an audio file or session folder directly anywhere on the window (supported formats: `.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`) — the dropzone glows emerald and auto-detects **Single File** vs. **Batch Folder** mode. You can also click **Browse Audio File** or **Browse Session Folder**, or use **Clear** to reset your selection. The header also provides quick **Campaign** and **Output Language** switchers.

### Pre-Flight Summary, Cost Estimate & Checkpoints
As soon as you pick or drop a file or folder (a loading spinner appears while probing long recordings), the **Pre-Flight Summary** card displays:
- Headline summary pills for **audio duration** and **parts** (plus **files pending** and **skipped** counts in **Batch Folder** mode)
- On **Paid Tier** only, an indicative USD cost estimate pill (`~$0.xx est.`) with an approximate-estimate disclaimer tooltip; cost estimates are strictly hidden on **Free Tier** and are never written into `*_notes.md`
- An actionable warning banner (localized in **EN** / **IT**) with a one-click **Enable Chunking** button whenever an audio file exceeds `250K` tokens or your selected model's API input limit
- **Checkpoint Resume Banners:** When partial progress is found (including immediately after cancelling or failing mid-run), Pre-Flight displays `"Saved progress found: X/Y parts — resuming automatically"`, switches the primary button to **Resume Transcription**, and provides a **Start Fresh** button to discard the saved checkpoint
- A collapsed **Technical details (API context & token limits)** panel with your active model's live `input_token_limit` / `output_token_limit` and estimated API call count

### Batch Overwrite Option
- In **Batch Folder** mode, files with an existing `<stem>_notes.md` are skipped automatically by default.
- Enable **Overwrite existing `*_notes.md` files in batch folder** if you want to regenerate notes (for example, after switching models or Output Language).

### Real-Time Execution
Click **Start Transcription** to run the non-blocking pipeline. Track progress with the live **elapsed timer (`MM:SS`)**, pulsing 5-step stepper (**Convert** -> **Split** -> **Upload** -> **Transcribe** -> **Save**), shimmer progress bar, cooldown countdown banner (when chunking), and **Technical Details / Activity Log** (collapsed by default; expand to inspect, select, or copy per-chunk and session token telemetry). A compact token badge (and indicative USD badge on **Paid Tier** only) appears in the **Generated Session Notes** header while keeping the saved `*_notes.md` file clean and portable. You can switch between **Light** (crisp paper) / **Dark** (obsidian emerald) themes and **EN / IT** interface languages instantaneously from the bottom of the left sidebar. Click **Cancel Run** at any time to abort safely while cleaning up remote and temporary files.

---

## 5. Free Tier Chunking, Output Language & Custom Prompt

### Output Language
- Select **Output Language** directly in the top-right of the **Transcribe** view (or in **Settings**):
  - **Auto (Match Audio Language)** writes headings and notes in the primary language spoken in the recording.
  - Or pick **English**, **Italian**, **Spanish**, **French**, **German**, or **Portuguese** to force the output language while keeping spoken dialogue natural.

### API Plan (Free Tier vs. Paid Tier), Quality Presets & Long Audio Chunking
Open **Settings** (organized into **Basic** and **Advanced** sub-tabs — every change auto-saves automatically):
1. In **Basic**, choose your **API Plan**:
   - **Free Tier:** Enables the configurable **Cooldown (sec)** (default `65s`) between chunks, before Phase 2 summary generation, and between batch files so rolling 1-minute TPM/RPM windows reset cleanly. Note the in-app **Privacy Notice**: under Google's Free Tier terms, uploaded audio and prompts may be used by Google to train models.
   - **Paid Tier:** Disables the inter-chunk cooldown (`0s`, chunks run back-to-back), pipelines upload + processing polling for the next chunk in the background while Gemini transcribes the current chunk (preserving full overlap continuity), and still keeps automatic backoff retries for unexpected `429` or `503` responses. According to Google's API terms, Paid Tier prompts and audio are not used to train models.
2. Apply any **One-Click Quality Preset** in **Basic**:
   - **Balanced (Recommended):** Low Phase 1 thinking, default summary, 60m chunking, and silence trimming enabled (preserves your active Free/Paid API plan).
   - **Economy / Free Tier:** Switches to Free Tier with 65s cooldown, off/low thinking, and silence trimming.
   - **Maximum Quality:** Default Phase 1 thinking and high Phase 2 reasoning (preserves your active Free/Paid API plan).
3. In **Advanced**, fine-tune both the **Phase 1 Transcription Model** and optional **Phase 2 Summary Model**, **Reasoning Controls**, **Trim long silences (> 2.5s)** (enabled by default), and **Chunking** (`60`-minute silence-aligned chunks with `60s` overlap stay enabled by default on all plans to prevent context compression and hallucinations on long sessions). Converted mono MP3 files are cached locally under the OS cache directory so resumed or re-run sessions skip re-converting the same recording.
4. DnD Scribe aligns cuts to natural pauses (`silencedetect`), runs Phase 1 across all chunks with local checkpoints (so daily RPD limits or interruptions resume cleanly), and then executes Phase 2 to produce one unified `## 1. Structured Session Summary` followed by one continuous `## 2. Cleaned Diarized Transcript`.

### Thinking Optimization & Split Phase 2 Model (Cost & Quality)
In **Settings** -> **Advanced**, you can independently tune models and reasoning for each phase:
- **Phase 2 Summary Model (Optional):** Keep `"Same as Phase 1 model"` or pick a higher-reasoning model specifically for the low-cost text-only Phase 2 summary call while keeping audio transcription on a fast/economical model.
- **Phase 1 Thinking (Audio):** Defaults to **Low (Recommended)**, keeping reasoning token costs low while improving speaker diarization and name consistency over zero thinking. You can also select **Off / Minimal (Lowest cost)** (`thinking_budget=0` with automatic fallback if a model requires `MINIMAL`/`LOW`) or **Model Default**.
- **Phase 2 Thinking (Summary):** Defaults to **Model Default** (or choose **High Reasoning**, **Low**, or **Off / Minimal**) for the single global summary call.

### Interface Language & Completion Alerts
In **Settings** -> **Basic** (or the sidebar **`EN | IT`** toggle):
- **Interface Language:** Instant runtime switching between **English** and **Italiano** (`en` / `it`), auto-detected from your OS locale on first launch.
- **Desktop notification when finished:** Sends a native OS notification (Windows toast, macOS Notification Center, Linux `notify-send`) on non-cancelled run completion.
- **Gentle chime sound when finished:** Plays a soft offline synthesized two-note chime via the Web Audio API when a run completes with processed output.

### Customizing the 2-Phase Prompts
1. In **Settings** -> **Advanced**, edit **Advanced Prompts (2-Phase Pipeline)**.
2. Customize either prompt independently while keeping `{party_info}`, `{output_language}`, and `{campaign_glossary}` placeholders (changes auto-save after a short pause):
   - **1. Chunk Diarization Prompt:** Used in Phase 1 on each audio segment (instructed to output *only* the cleaned, diarized transcript without intermediate summaries).
   - **2. Final Summary Prompt:** Used in Phase 2 in a single text-only call over the full merged transcript to generate `## 1. Structured Session Summary`.
3. Click **Reset to Default** on either prompt at any time to restore and save immediately.

---

## 6. Previewing, Editing & Exporting Session Notes

Once transcription finishes (or when you select a recording with an existing `*_notes.md`), the **Generated Session Notes** reader displays your formatted Markdown with:
- **`Summary | Transcript | Full`** section tabs (defaults to **Summary** when present)
- **Non-repeating 9-color speaker tags** (emerald for the DM plus 8 distinct harmonious player slots pre-seeded from your active roster) plus ordered lists, blockquotes, and pipe tables
- **In-Notes Search** with live highlighting and Prev/Next jump arrows
- **Quick Fix (Find & Replace)** with live match counting, **Case sensitive** / **Whole word** toggles (Unicode-safe for accented names), and atomic **Replace & Save**
- **Suggested Glossary Terms** extracted offline (zero API cost) from the summary — click any `+ Term` chip or **Add All** to append to your active campaign glossary
- Action buttons:
  - **Copy Recap** — Copies only the summary section (ideal for Discord/WhatsApp).
  - **Copy Markdown** — Copies the entire `*_notes.md` file to your clipboard.
  - **Regenerate Summary** — Re-runs only the text-only Phase 2 summary call without re-uploading audio.
  - **Open File** — Opens `<stem>_notes.md` in your default Markdown editor.
  - **Open Folder** — Reveals `<stem>_notes.md` in Windows Explorer or macOS Finder.
  - **Fullscreen** — Expands the reader across the window (press **`Esc`** to exit).

The generated `<stem>_notes.md` file is standard, portable Markdown containing only your structured summary and cleaned diarized transcript (free of token telemetry, cost estimates, or app metadata), so it works smoothly with any note-taking app, wiki, chat tool, or knowledge base.

---

## 7. Troubleshooting

| Issue | Possible Cause | Resolution |
| :--- | :--- | :--- |
| **Windows `Python.Runtime.Loader.Initialize` Error** | Downloaded `.zip` files carry Windows Mark of the Web (`Zone.Identifier`) and a strict policy blocked `Python.Runtime.dll`. | Ensure `DnD Scribe.exe.config` stays alongside `DnD Scribe.exe`. If the error persists, right-click the `.zip` -> **Properties** -> check **Unblock** before extracting, or run `Get-ChildItem -Recurse \| Unblock-File` in PowerShell inside the extracted folder. |
| **Authentication Error** | Invalid, expired, or empty `GEMINI_API_KEY`. | Re-enter a valid key from Google AI Studio in **Settings** (it auto-saves automatically) and press **Enter** or click **Load Models**. |
| **Quota / Rate Limit (`429`)** | Gemini API rate limit or daily quota exceeded. | Enable **Split long audio into chunks (Free Tier mode)** in Settings (`60 min` / `60s` overlap / `65s` cooldown). If a daily RPD quota is hit mid-session, re-run the same file later to resume from the saved checkpoint. |
| **Model Overloaded (`503 UNAVAILABLE`)** | Temporary high-demand spike on the selected Gemini model. | DnD Scribe automatically retries transient `503` / `5xx` errors with backoff (`10s`, `25s`, `45s`). If all retries fail during peak demand, wait a minute or switch to another Gemini 4+ model in **Settings**. |
| **Empty Response / `RECITATION` or `SAFETY` Block** | Published copyrighted podcast triggering `finish_reason=RECITATION`, a safety block, or a model returning empty text with `thinking_budget=0`. | DnD Scribe automatically falls back across thinking modes (`budget=0` -> `MINIMAL` -> `LOW` -> default) on non-policy empty responses and logs the exact `finish_reason`, `block_reason`, and token counts. `RECITATION` typically affects published podcasts (e.g., *The Adventure Zone*) rather than private recordings. |
| **Audio Conversion Failed** | Corrupted audio file or unsupported codec inside container. | Verify the source file plays locally; re-export as `.wav` or `.mp3` and retry. |
| **Batch Skipped All Files** | Every audio file already has a corresponding `*_notes.md`. | Enable **Overwrite existing `*_notes.md` files** in Batch mode or move existing notes files. |
