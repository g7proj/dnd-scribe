# Changelog

All notable changes to **DnD Scribe** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-21

### Added
- **Desktop Application (Windows & macOS):** Cross-platform `pywebview` shell with the offline **"Emerald Grimoire"** UI (Dark Obsidian Emerald & Crisp Paper Light themes), bundled offline fonts (Fraunces, Inter, JetBrains Mono), and instant **English / Italian** localization.
- **Google Gemini 4+ Pipeline:** Dynamic model discovery with optional preview/dated filter, split Phase 1 (transcription) and Phase 2 (summary) model selection, configurable per-phase thinking budgets (`low` default on Phase 1 with safe fallbacks), and Files API upload/polling with guaranteed cleanup.
- **Zero-Dependency Audio Processing:** Bundled `ffmpeg` via `imageio-ffmpeg` for mono 64 kbps MP3 normalization, default conservative silence trimming, LRU local MP3 caching, and 60-minute silence-aligned chunking with overlap and resumable checkpoints.
- **Party Roster & Campaign Glossary:** Player/character/DM roster management, named campaign presets, canonical glossary support, and offline zero-cost glossary term suggestions after transcription.
- **Pre-Flight Inspection & API Plan Support:** Duration probing, live token-limit checks, Paid Tier indicative USD cost estimates (hidden on Free Tier and excluded from `*_notes.md`), Free Tier cooldown pacing, and Paid Tier upload/polling pipelining.
- **Enhanced Notes Reader:** `Summary | Transcript | Full` tabs, 9-color non-repeating speaker tags, safe Markdown rendering (lists, blockquotes, tables), in-notes search, Unicode-safe Quick Fix Find & Replace, **Regenerate Summary**, **Copy Recap**, **Copy Markdown**, fullscreen mode, and completion alerts (desktop notification + gentle Web Audio chime).
- **Portable Packaging & CI/CD:** Custom Emerald Grimoire app icons (`icon.png`, `icon.ico`, `icon.icns`), PyInstaller frozen resource resolution, Windows `DnD Scribe.exe.config` (`loadFromRemoteSources`) for Mark-of-the-Web portable `.zip` compatibility, Windows `CREATE_NO_WINDOW` handling for `ffmpeg`, reproducible `dnd-scribe.spec`, and GitHub Actions CI + Release workflows producing portable **Windows x64** and **macOS arm64** `.zip` archives with `SHA256SUMS.txt`.
