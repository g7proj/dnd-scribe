---
trigger: always_on
description: Mandatory architecture, coding, security, and documentation standards for DnD Scribe.
---

# DnD Scribe Project Standards

All agents working in this workspace MUST obey these rules without exception:

1. **English Only**: Write all code, identifiers, UI strings, log outputs, Google-style docstrings, inline comments, commit messages, and documentation strictly in clear, idiomatic English.
2. **Modular Core/UI Separation**:
   - Keep all business logic, `platformdirs` config persistence, `imageio-ffmpeg` audio conversion, `google-genai` API calls, and async orchestration in `src/core/`.
   - Keep all Flet presentation code in `src/ui/`.
   - Never call Gemini APIs, `imageio-ffmpeg`, subprocesses, or blocking I/O inside `src/ui/` callbacks.
3. **Strict Typing, Security & Error Handling**:
   - Follow PEP 8, use strict Python type hints (`typing`), Pydantic v2 models for configuration/data schemas, and Google-style docstrings.
   - Never hardcode, commit, or log `GEMINI_API_KEY`. Store it locally via `platformdirs` and mask it in the UI.
   - Gracefully handle Gemini quota/rate-limit (`429` / `RESOURCE_EXHAUSTED`), authentication, network, and audio conversion errors, surfacing clear messages to the UI while cleaning up temporary local MP3s and remote Gemini files in `finally` blocks.
4. **Non-Blocking Async Pipeline**:
   - Execute conversion, upload, polling (`PROCESSING` -> `ACTIVE`), generation, and cleanup asynchronously without freezing the Flet UI, reporting progress via typed events/callbacks.
5. **Unit Testing Discipline**:
   - Every new or modified `src/core/` behavior requires `pytest` unit tests mocking `google-genai` and `imageio-ffmpeg` (never hit live external APIs or real audio transcoding in unit tests).
6. **Mandatory Documentation Updates**:
   - Always update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md` whenever features, configuration schemas, dependencies, build steps, or project files are added, modified, or removed.
7. **Repository Hygiene**:
   - Never commit API keys, `.env` files, local config files, or large session recordings in `audio/`.
