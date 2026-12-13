# DnD Scribe — User Guide

> Step-by-step guide to configuring DnD Scribe, transcribing your TTRPG sessions, and building a campaign knowledge base in Google NotebookLM.

---

## Table of Contents

1. [Obtaining & Configuring a Gemini API Key](#1-obtaining--configuring-a-gemini-api-key)
2. [Selecting a Gemini Model](#2-selecting-a-gemini-model)
3. [Configuring the Party Roster & Campaign Presets](#3-configuring-the-party-roster--campaign-presets)
4. [Single-File vs. Batch Folder Workflow](#4-single-file-vs-batch-folder-workflow)
5. [Advanced Settings & Custom System Prompt](#5-advanced-settings--custom-system-prompt)
6. [Importing Output into NotebookLM](#6-importing-output-into-notebooklm)
7. [Troubleshooting](#7-troubleshooting)

---

## 1. Obtaining & Configuring a Gemini API Key

1. Sign in to [Google AI Studio](https://aistudio.google.com/) with your Google account.
2. Navigate to **Get API key** and select **Create API key**.
3. Open **DnD Scribe** and click **Settings** in the top-right corner to open the slide-over Settings drawer.
4. Paste your key into the **Gemini API Key** field (masked by default). Pressing **Enter**, moving focus out of the field, or clicking **Save Settings** automatically loads available Gemini models.

> [!IMPORTANT]
> Your API key is stored locally inside your OS user configuration directory (managed by `platformdirs`) and is never logged or shared externally beyond official Google Gemini API requests. Keep your key private and avoid sharing screenshots with the reveal toggle enabled.

---

## 2. Selecting a Gemini Model

1. Once an API key is entered in Settings, DnD Scribe automatically fetches models (or click **Load Models** at any time to refresh the list).
2. DnD Scribe queries `client.models.list()` and filters the **Gemini Model** dropdown to transcription-capable **Gemini 4+** models (automatically hiding legacy generations, image/TTS/live-audio models, and low-context models).
3. By default, preview, experimental, and dated snapshot builds are hidden. Enable **Show preview & dated models** below the dropdown if you want to test preview or pinned snapshot releases.
4. If you clicked **Save Settings** before selecting a model, the Settings drawer stays open after loading models so you can choose your preferred model and click **Save Settings** to confirm.

> [!TIP]
> For multi-hour D&D sessions (2–5+ hours), select a Gemini model with a large audio context window and strong reasoning capabilities for accurate speaker diarization.

---

## 3. Configuring the Party Roster & Campaign Presets

Accurate speaker diarization relies on knowing who is at the table:

1. In the **Party Roster** section, click **Add Member** to add rows for each participant:
   - **Player Name:** The real-world speaker's name (e.g., `Gianluca`, `Denis`).
   - **Character Name:** Their in-game PC name (e.g., `Resner`, `Thorin`), or leave blank / label as `Dungeon Master` for the DM.
   - **Class / Role:** Character class, subclass, or narrative role (e.g., `Paladin`, `Rogue`, `DM`).
   - **Dungeon Master (DM):** Toggle this flag on for the Game Master / Dungeon Master.
2. **Campaign Presets:**
   - Enter a campaign name (e.g., `Curse of Strahd`) and click **Save Preset** to store the roster locally.
   - Use the **Campaign Preset** dropdown to switch between campaigns instantly, or delete outdated presets.

---

## 4. Single-File vs. Batch Folder Workflow

DnD Scribe accepts `.aac`, `.m4a`, `.wav`, `.mp3`, and `.ogg` audio files.

### Option A: Single-File Mode
1. Choose **Single File** mode.
2. Click **Browse Audio File** and select your session recording (e.g., `2026_05_12_session_08.m4a`).
3. Click **Start Transcription**.

### Option B: Batch Folder Mode
1. Choose **Batch Folder** mode.
2. Click **Browse Session Folder** and select your campaign recordings folder.
3. Click **Start Transcription**.
4. DnD Scribe scans the folder for supported audio extensions and **automatically skips** any recording that already has a matching `<audio_stem>_notes.md` file in the same directory.

### What Happens During Processing
1. **Local Optimization:** The audio is converted to mono 64 kbps MP3 in a temporary folder using the bundled `ffmpeg` (`imageio-ffmpeg`) to minimize upload time and bandwidth.
2. **Upload & Server Processing:** The temporary MP3 is uploaded via the Gemini Files API and polled until its status becomes `ACTIVE`.
3. **Transcription & Summarization:** Gemini generates a structured session summary and cleaned diarized transcript.
4. **Output & Cleanup:** The resulting Markdown is saved alongside the source audio as `<audio_stem>_notes.md`, while both the temporary local MP3 and the remote Gemini file are cleaned up automatically.

Real-time status updates and progress logs appear in the **Activity Log** panel without freezing the UI.

---

## 5. Advanced Settings, Free Tier Chunking & Custom System Prompt

1. Open **Settings** and expand the collapsible **Advanced Settings** section.

### Free Tier / Long Audio Chunking
If you are using the Google Gemini **Free Tier** (e.g., `5 RPM`, `250K TPM`, `20 RPD`), long multi-hour recordings can exceed per-minute token limits in a single request:
1. Enable **Split long audio into chunks (Free Tier mode)**.
2. Adjust the parameters if needed (defaults work out of the box for Free Tier):
   - **Chunk (min):** `60` — Recordings shorter than this are still processed in one direct call.
   - **Overlap (sec):** `60` — Leads each subsequent chunk with 60 seconds of prior audio for voice/context continuity without duplicating dialogue (even across off-topic breaks).
   - **Cooldown (sec):** `65` — Waits between API calls so rolling 1-minute TPM/RPM windows reset cleanly.
3. DnD Scribe aligns cuts to natural pauses (`silencedetect`), carries rolling plot context across parts, merges all segment summaries via Map-Reduce, and saves local checkpoints so interrupted runs (or daily RPD limits) resume from the last completed part.

### Custom System Prompt
1. Edit the **System Prompt Template** to match your campaign tone, output language, or note-taking style.
2. Keep the `{party_info}` placeholder in your prompt wherever you want DnD Scribe to inject the formatted Party Roster table automatically (if omitted, DnD Scribe appends the roster automatically).
3. Click **Reset to Default** at any time to restore the built-in prompt template, then click **Save Settings** to persist your changes.

---

## 6. Importing Output into NotebookLM

Each generated `*_notes.md` file is structured specifically for clean ingestion into [Google NotebookLM](https://notebooklm.google.com/):

1. Open NotebookLM and create a notebook for your campaign (e.g., *Waterdeep Campaign Lore*).
2. Click **Add sources** -> **Upload** (or **Copied text** / **Markdown**) and select your generated `*_notes.md` files.
3. As your campaign grows, upload each new session's `_notes.md` file to the same notebook.
4. Ask cross-session questions in NotebookLM, such as:
   - *"Which NPCs have mentioned the Obsidian Key across all sessions?"*
   - *"Summarize every debt or promise the party made in the last three sessions."*
   - *"Track all loot and magic items currently carried by Resner."*

---

## 7. Troubleshooting

| Issue | Possible Cause | Resolution |
| :--- | :--- | :--- |
| **Authentication Error** | Invalid, expired, or empty `GEMINI_API_KEY`. | Re-enter a valid key from Google AI Studio in Settings and click **Save**. |
| **Quota / Rate Limit (`429`)** | Gemini API rate limit or daily quota exceeded. | Enable **Split long audio into chunks (Free Tier mode)** in Advanced Settings (`60 min` / `60s` overlap / `65s` cooldown). If a daily RPD quota is hit mid-session, re-run the same file later to resume from the saved checkpoint. |
| **Audio Conversion Failed** | Corrupted audio file or unsupported codec inside container. | Verify the source file plays locally; re-export as `.wav` or `.mp3` and retry. |
| **Batch Skipped All Files** | Every audio file already has a corresponding `*_notes.md`. | Rename or move existing `_notes.md` files if you intentionally want to regenerate notes. |
