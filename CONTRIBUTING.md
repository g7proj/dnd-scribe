# Contributing to DnD Scribe

Thank you for your interest in contributing to **DnD Scribe**! This guide covers our local development setup, architectural boundaries, and pull request checklist.

---

## Development Setup

1. **Fork & clone** the repository:
   ```bash
   git clone https://github.com/g7proj/dnd-scribe.git
   cd dnd-scribe
   ```

2. **Create a virtual environment** and install runtime + dev dependencies:

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -e ".[dev]"
   ```

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

3. **Run the application:**
   ```bash
   python -m src.main
   ```

---

## Coding & Architecture Standards

1. **English-Only Codebase & Docs:** All source code, identifiers, UI strings, Google-style docstrings, comments, commit messages, and documentation files must be written in clear, idiomatic **English**.
2. **Strict Core / UI Separation:**
   - `src/core/` holds configuration persistence (`platformdirs`), prompt templates, audio transcoding/splitting (`imageio-ffmpeg`), Gemini API integration (`google-genai`), pre-flight checks, OS helpers, and async pipeline orchestration. It must **never** import `webview`.
   - `src/ui/` holds the `pywebview` window launcher, `DesktopBridge`, and offline web assets (`src/ui/web/`). It must **never** import `google.genai`, `imageio_ffmpeg`, or `subprocess`.
3. **Typing, Validation & Security:**
   - Follow PEP 8 (`ruff`) and strict typing (`mypy --strict`).
   - Use Pydantic v2 models for configuration and data transfer objects.
   - Never hardcode, commit, or log `GEMINI_API_KEY`.
   - Clean up temporary audio files and remote Gemini Files API uploads inside `finally` blocks.
4. **Unit Testing Rules:**
   - All changes in `src/core/` must include `pytest` unit tests.
   - Mock `google.genai` and `imageio_ffmpeg` / subprocess calls—unit tests must run completely offline with zero live API or transcoding calls.
5. **Mandatory Documentation Sync:**
   - Whenever you add, modify, or remove features, configuration schemas, dependencies, or project files, update `README.md`, `docs/USAGE.md`, and `docs/ARCHITECTURE.md` in the same pull request.

---

## Branching & Pull Request Workflow

`main` is protected and requires passing CI checks via Pull Requests:

1. **Branch off `main`:** Create a focused branch using a Conventional prefix (`feat/<slug>`, `fix/<slug>`, `docs/<slug>`, `refactor/<slug>`, `test/<slug>`, `ci/<slug>`, or `chore/<slug>`). Never commit, push, or force-push directly to `main`.
2. **Use Conventional Commits:** Write clear, concise English commit messages (e.g., `feat: add campaign glossary export`, `fix: handle empty audio path`).
3. **Verify locally & open a PR:** Run the checklist below, push your branch, and open a Pull Request targeting `main` with a concise summary and verification results.
4. **Wait for CI:** Merge only after the GitHub Actions CI checks pass across `ubuntu-latest`, `windows-latest`, and `macos-15` (use *Squash and merge* or *Rebase and merge* to keep history clean).

---

## Pull Request Checklist

Before opening a pull request, ensure all checks pass locally:

```bash
# 1. Run mocked unit test suite
pytest -v

# 2. Check linting and formatting
ruff check .

# 3. Verify strict static typing
mypy src
```

Please keep pull requests focused on a single feature or bug fix and describe any UI changes or new configuration fields clearly in your PR description.
