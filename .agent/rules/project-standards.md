---
trigger: always_on
description: Mandatory architecture, coding, security, and documentation standards for DnD Scribe.
---

# DnD Scribe Project Standards

All agents working in this workspace MUST obey these rules without exception:

1. **English Codebase & UI Localization**: Write all code, identifiers, technical logs, Google-style docstrings, inline comments, commit messages, documentation, and the default UI locale (`src/ui/web/locales/en.json`) strictly in clear, idiomatic English. Translated offline UI locale bundles under `src/ui/web/locales/` (e.g., `it.json`) are permitted.
2. **Modular Core/UI Separation**:
   - Keep all business logic, `platformdirs` config persistence, `imageio-ffmpeg` audio conversion/splitting, `google-genai` API calls, pre-flight estimation, OS file launchers, and async orchestration in `src/core/`.
   - Keep `pywebview` window creation, the JS-Python `DesktopBridge`, and offline HTML/CSS/JS assets in `src/ui/`.
   - Never import `google.genai`, `imageio_ffmpeg`, or `subprocess` inside `src/ui/`, and never import `webview` inside `src/core/`.
3. **Strict Typing, Security & Error Handling**:
   - Follow PEP 8, use strict Python type hints (`typing`), Pydantic v2 models for configuration/data schemas, and Google-style docstrings.
   - Never hardcode, commit, or log `GEMINI_API_KEY`. Store it locally via `platformdirs` and mask it in the UI.
   - Gracefully handle Gemini quota/rate-limit (`429` / `RESOURCE_EXHAUSTED`), authentication, network, and audio conversion errors, surfacing clear messages to the UI while cleaning up temporary local MP3s and remote Gemini files in `finally` blocks.
4. **Non-Blocking Async Pipeline**:
   - Execute conversion, chunking, upload, polling (`PROCESSING` -> `ACTIVE`), generation, and cleanup asynchronously on a background event loop without freezing the `pywebview` UI, reporting progress via typed events.
5. **Unit Testing Discipline**:
   - Every new or modified `src/core/` and `src/ui/bridge.py` behavior requires `pytest` unit tests mocking `google-genai` and `imageio-ffmpeg` (never hit live external APIs or real audio transcoding in unit tests).
6. **Mandatory Documentation Updates**:
   - Always update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md` whenever features, configuration schemas, dependencies, build steps, or project files are added, modified, or removed.
7. **Repository Hygiene**:
   - Never commit API keys, `.env` files, local config files, or large session recordings in `audio/`.
8. **Git Branching & Pull Request Workflow**:
   - Never commit or push directly to `main`, and never force-push or rewrite history on `main`.
   - Always create a dedicated branch off an up-to-date `main` using a descriptive Conventional prefix (`feat/<slug>`, `fix/<slug>`, `docs/<slug>`, `refactor/<slug>`, `test/<slug>`, `ci/<slug>`, or `chore/<slug>`).
   - Keep commits focused and write concise English **Conventional Commits** (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `ci:`, `chore:`).
   - Run `pytest -v`, `ruff check .`, and `mypy src` locally before pushing; then push the branch and open a Pull Request targeting `main` so all required GitHub Actions CI checks pass before merging. Never bypass branch protection unless explicitly directed by the maintainer.
   - Only create release tags (`vX.Y.Z`) from verified commits on `main` whose version matches `src/__init__.py` (`__version__`) and `pyproject.toml`, and never overwrite an already published release tag.
