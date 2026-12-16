# DnD Scribe — User Guide

> Step-by-step guide to configuring DnD Scribe, inspecting sessions with Pre-Flight checks, transcribing recordings, and building a campaign knowledge base in Google NotebookLM.

---

## Table of Contents

1. [Obtaining & Configuring a Gemini API Key](#1-obtaining--configuring-a-gemini-api-key)
2. [Selecting a Gemini Model](#2-selecting-a-gemini-model)
3. [Configuring the Party Roster & Campaign Presets](#3-configuring-the-party-roster--campaign-presets)
4. [Single-File vs. Batch Folder Workflow](#4-single-file-vs-batch-folder-workflow)
5. [Free Tier Chunking, Output Language & Custom Prompt](#5-free-tier-chunking-output-language--custom-prompt)
6. [Previewing Notes & Importing into NotebookLM](#6-previewing-notes--importing-into-notebooklm)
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
2. Your working roster edits are saved automatically.
3. **Campaign Presets:**
   - Enter a campaign name (e.g., `Curse of Strahd`) and click **Save Preset** to store a named preset.
   - Use the **Campaign Preset** dropdown to switch between campaigns, or click **Delete** to remove a preset.

---

## 4. Single-File vs. Batch Folder Workflow

In the **Transcribe** view, choose **Single File** or **Batch Folder** (supported formats: `.aac`, `.m4a`, `.wav`, `.mp3`, `.ogg`).

### Pre-Flight Queue & Live Gemini API Token Check
As soon as you pick a file or folder, the **Pre-Flight Queue & Token Estimate** card displays:
- Your active Gemini model's live API `input_token_limit` and `output_token_limit`
- Counts of **Pending**, **Skipped**, **Est. Calls**, and **Total Audio** duration
- Each recording's duration, estimated tokens per request, chunk count (when enabled), and status pill (`Ready`, `Skip (_notes.md)`, or `Split Recommended`)
- An actionable warning banner with a one-click **Enable Free Tier Mode** button whenever an audio file exceeds `250K` tokens or your selected model's API input limit

### Batch Overwrite Option
- In **Batch Folder** mode, files with an existing `<stem>_notes.md` are skipped automatically by default.
- Enable **Overwrite existing `*_notes.md` files in batch folder** if you want to regenerate notes (for example, after switching models or Output Language).

### Real-Time Execution
Click **Start Transcription** to run the non-blocking pipeline. Track progress across the 5-step stepper (**Convert** -> **Split** -> **Upload** -> **Transcribe** -> **Save**), cooldown countdown banner (when chunking), and collapsible **Activity Log** (where log lines can be selected directly with the mouse or copied with **Copy**). You can also switch between **Light** and **Dark** appearance themes from the bottom of the left sidebar. Click **Cancel Run** at any time to abort safely while cleaning up remote and temporary files.

---

## 5. Free Tier Chunking, Output Language & Custom Prompt

### Output Language
- Select **Output Language** directly in the top-right of the **Transcribe** view (or in **Settings**):
  - **Auto (Match Audio Language)** writes headings and notes in the primary language spoken in the recording.
  - Or pick **English**, **Italian**, **Spanish**, **French**, **German**, or **Portuguese** to force the output language while keeping spoken dialogue natural.

### Free Tier / Long Audio Chunking
If you use the Google Gemini **Free Tier** (e.g., `5 RPM`, `250K TPM`, `20 RPD`), open **Settings**:
1. Enable **Split long audio into chunks (Free Tier mode)**.
2. Defaults work out of the box for Free Tier:
   - **Chunk (min):** `60` — Recordings shorter than this still run in one direct call.
   - **Overlap (sec):** `60` — Leads each subsequent chunk with 60 seconds of prior audio for speaker continuity without duplicating dialogue (even across off-topic breaks).
   - **Cooldown (sec):** `65` — Waits between API calls so rolling 1-minute TPM/RPM windows reset cleanly.
3. DnD Scribe aligns cuts to natural pauses (`silencedetect`), carries rolling plot context across parts, merges all segment summaries via Map-Reduce, and saves local checkpoints so interrupted runs (or daily RPD limits) resume from the last completed part.

### Custom System Prompt
1. In **Settings**, expand **Advanced System Prompt**.
2. Keep `{party_info}` and `{output_language}` placeholders wherever you want DnD Scribe to inject the Party Roster and Output Language automatically.
3. Click **Reset to Default** at any time, then **Save Settings**.

---

## 6. Previewing Notes & Importing into NotebookLM

Once transcription finishes, the **Generated Session Notes** card displays your Markdown notes directly in the app (with tab switching for batch runs) plus quick actions:
- **Copy Markdown** — Copies the entire file to your clipboard so you can paste straight into NotebookLM.
- **Open File** — Opens `<stem>_notes.md` in your default Markdown editor.
- **Open Folder** — Reveals `<stem>_notes.md` in Windows Explorer or macOS Finder.

### Importing into Google NotebookLM
1. Open [Google NotebookLM](https://notebooklm.google.com/) and create a notebook for your campaign.
2. Click **Add sources** -> **Upload** (or **Copied text**) and add your generated `*_notes.md` files.
3. Ask cross-session questions such as:
   - *"Which NPCs have mentioned the Obsidian Key across all sessions?"*
   - *"Summarize every debt or promise the party made in the last three sessions."*
   - *"Track all loot and magic items currently carried by Resner."*

---

## 7. Troubleshooting

| Issue | Possible Cause | Resolution |
| :--- | :--- | :--- |
| **Authentication Error** | Invalid, expired, or empty `GEMINI_API_KEY`. | Re-enter a valid key from Google AI Studio in **Settings** and click **Save Settings**. |
| **Quota / Rate Limit (`429`)** | Gemini API rate limit or daily quota exceeded. | Enable **Split long audio into chunks (Free Tier mode)** in Settings (`60 min` / `60s` overlap / `65s` cooldown). If a daily RPD quota is hit mid-session, re-run the same file later to resume from the saved checkpoint. |
| **Model Overloaded (`503 UNAVAILABLE`)** | Temporary high-demand spike on the selected Gemini model. | DnD Scribe automatically retries transient `503` / `5xx` errors with backoff (`10s`, `25s`, `45s`). If all retries fail during peak demand, wait a minute or switch to another Gemini 4+ model in **Settings**. |
| **Audio Conversion Failed** | Corrupted audio file or unsupported codec inside container. | Verify the source file plays locally; re-export as `.wav` or `.mp3` and retry. |
| **Batch Skipped All Files** | Every audio file already has a corresponding `*_notes.md`. | Enable **Overwrite existing `*_notes.md` files** in Batch mode or move existing notes files. |
