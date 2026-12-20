"""Unit tests for notes section splitting, atomic Find & Replace, and glossary helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core.config_manager import PartyMember
from src.core.exceptions import DnDScribeError
from src.core.notes_tools import (
    count_note_matches,
    extract_glossary_suggestions,
    merge_glossary_terms,
    replace_in_notes_file,
    split_notes_sections,
)


def test_split_notes_sections_en_it_and_fallbacks() -> None:
    """Section splitter should separate EN/IT transcript headings and handle missing ones."""
    en_doc = (
        "## 1. Structured Session Summary\n\nSummary body.\n\n"
        "## 2. Cleaned Diarized Transcript\n\n**[Denis / Resner]:** Hello!"
    )
    en_sections = split_notes_sections(en_doc)
    assert en_sections.summary_markdown == "## 1. Structured Session Summary\n\nSummary body."
    assert en_sections.transcript_markdown == "**[Denis / Resner]:** Hello!"
    assert en_sections.full_markdown == en_doc

    it_doc = (
        "## 1. Riassunto Strutturato\n\nTesto.\n\n"
        "## 2. Trascrizione Pulita\n\n**[Denis / Resner]:** Ciao!"
    )
    it_sections = split_notes_sections(it_doc)
    assert it_sections.summary_markdown == "## 1. Riassunto Strutturato\n\nTesto."
    assert it_sections.transcript_markdown == "**[Denis / Resner]:** Ciao!"

    summary_only = "## 1. Structured Session Summary\n\nOnly summary."
    only_sections = split_notes_sections(summary_only)
    assert only_sections.summary_markdown == summary_only
    assert only_sections.transcript_markdown == ""

    empty_sections = split_notes_sections("")
    assert empty_sections.summary_markdown == ""
    assert empty_sections.transcript_markdown == ""


def test_count_and_replace_in_notes_file_options(tmp_path: Path) -> None:
    """Find & Replace should support case/whole-word options, accents, and backslashes."""
    notes_file = tmp_path / "session_notes.md"
    original = (
        "## 1. Structured Session Summary\n\n"
        "Niccolò met niccolò and Niccolòs. Osgell went to Waterdeep.\n\n"
        "## 2. Cleaned Diarized Transcript\n\n"
        "**[DM]:** Osgell speaks to osgell."
    )
    notes_file.write_text(original, encoding="utf-8")

    assert count_note_matches(original, "niccolò", case_sensitive=False, whole_word=True) == 2
    assert count_note_matches(original, "Niccolò", case_sensitive=True, whole_word=True) == 1
    assert count_note_matches(original, "", case_sensitive=False) == 0

    # Replace with literal backslash sequence (must not be parsed as regex backreference)
    res = replace_in_notes_file(
        notes_file,
        "osgell",
        r"Osgel\1",
        case_sensitive=False,
        whole_word=True,
    )
    assert res.replacements == 3
    assert r"Osgel\1" in res.content
    assert "osgell" not in res.content.lower()
    assert notes_file.read_text(encoding="utf-8") == res.content
    assert r"Osgel\1" in res.sections.transcript_markdown

    # Zero matches leaves file untouched (mtime preserved)
    before_mtime = notes_file.stat().st_mtime_ns
    no_op = replace_in_notes_file(notes_file, "DoesNotExist", "Replacement")
    assert no_op.replacements == 0
    assert notes_file.stat().st_mtime_ns == before_mtime

    # Empty search leaves file untouched
    empty_op = replace_in_notes_file(notes_file, "", "Replacement")
    assert empty_op.replacements == 0


def test_replace_in_notes_file_missing_raises(tmp_path: Path) -> None:
    """Missing target notes file should raise DnDScribeError."""
    with pytest.raises(DnDScribeError):
        replace_in_notes_file(tmp_path / "missing_notes.md", "foo", "bar")


def test_extract_glossary_suggestions_en_it_and_filters() -> None:
    """Glossary extractor should parse EN/IT entity sections and filter duplicates."""
    summary = """\
## 1. Structured Session Summary

### Chronological Key Events
- **Battle at the Gate:** Not an NPC subsection.

### NPCs Encountered
- **Baron Strahd (Vampire Lord):** Watched from afar.
- **Resner:** Party paladin (should be excluded).
- **Osgel:** Already in glossary.
- **None:** Placeholder stopword.
- **This Name Has Far Too Many Words:** Rejected by word limit.

### Luoghi Esplorati
- **Castello di Ravenloft:** Dark fortress.
- **Barovia:** Misty valley.
- **Castello di Ravenloft:** Duplicate mention.

### Loot, Magic Items & Rewards
- **Sunblade:** Excluded non-entity section.
"""
    members = [PartyMember(player_name="Denis", character_name="Resner", is_dm=False)]
    suggestions = extract_glossary_suggestions(
        summary,
        existing_glossary="Osgel, Tirin",
        party_members=members,
    )
    assert suggestions == ["Baron Strahd", "Castello di Ravenloft", "Barovia"]

    # Verify max_suggestions cap (default 20)
    many_lines = ["### NPCs Encountered"] + [f"- **NPC_{i}:** desc" for i in range(30)]
    capped = extract_glossary_suggestions("\n".join(many_lines))
    assert len(capped) == 20
    assert capped[0] == "NPC_0"
    assert capped[-1] == "NPC_19"


def test_merge_glossary_terms_preserves_style_and_deduplicates() -> None:
    """Merging glossary terms should preserve comma vs newline formatting."""
    assert merge_glossary_terms("", ["Osgel", "Tirin", "osgel"]) == "Osgel, Tirin"
    assert merge_glossary_terms("Osgel, Tirin", ["tirin", "Waterdeep"]) == (
        "Osgel, Tirin, Waterdeep"
    )
    assert merge_glossary_terms("Osgel\nTirin", ["Tirin", "Waterdeep", " "]) == (
        "Osgel\nTirin\nWaterdeep"
    )
