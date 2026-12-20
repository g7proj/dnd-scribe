"""Utilities for splitting session notes, atomic Find & Replace, and glossary extraction."""

from __future__ import annotations

import os
import re
import tempfile
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, Field

from src.core.exceptions import DnDScribeError
from src.core.prompts import TRANSCRIPT_HEADING_PATTERN, PartyMemberLike

_MD_HEADING_PATTERN = re.compile(r"^#{2,4}\s+(.+)$")
_BOLD_SUBSECTION_PATTERN = re.compile(r"^\s*(?:[-*]\s+)?\*\*([^*\n]+?)\*\*:?\s*$")
_BOLD_BULLET_LEAD_PATTERN = re.compile(r"^\s*[-*]\s+\*\*([^*\n]+?)\*\*")
_PAREN_PATTERN = re.compile(r"\s*\([^)]*\)")
_WHITESPACE_PATTERN = re.compile(r"\s+")
_GLOSSARY_SPLIT_PATTERN = re.compile(r"[\n,;]+")

_TARGET_SUBSECTION_KEYWORDS: tuple[str, ...] = (
    "npc",
    "png",
    "personaggi",
    "characters encountered",
    "location",
    "luoghi",
    "places",
    "posti",
    "faction",
    "fazioni",
    "deit",
    "divinit",
    "organization",
    "organizzazion",
    "gild",
    "guild",
)

_GENERIC_TERM_STOPWORDS: frozenset[str] = frozenset(
    {
        "none",
        "n/a",
        "nessuno",
        "nessuna",
        "unknown",
        "sconosciuto",
        "various",
        "vari",
        "other",
        "altro",
        "dm",
        "dungeon master",
        "party",
        "gruppo",
        "summary",
        "riassunto",
        "notes",
        "note",
        "npcs",
        "png",
        "locations",
        "luoghi",
        "factions",
        "fazioni",
        "loot",
        "rewards",
        "quests",
        "clues",
        "mysteries",
    }
)


class NotesSections(BaseModel):
    """Structured split of a Markdown session notes document."""

    summary_markdown: str = ""
    transcript_markdown: str = ""
    full_markdown: str = ""


class ReplaceResult(BaseModel):
    """Result returned by atomic Find & Replace operations on a notes file."""

    replacements: int = 0
    content: str = ""
    sections: NotesSections = Field(default_factory=NotesSections)


def _write_text_atomically(path: Path, content: str) -> None:
    """Write UTF-8 text atomically via a same-directory temp file and ``os.replace``."""
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def split_notes_sections(markdown_text: str) -> NotesSections:
    """Split a generated Markdown notes file into summary and transcript sections.

    Args:
        markdown_text: Full Markdown contents of a ``*_notes.md`` file.

    Returns:
        ``NotesSections`` containing trimmed summary and transcript bodies plus
        the unmodified full Markdown text.
    """
    match = TRANSCRIPT_HEADING_PATTERN.search(markdown_text)
    if match:
        return NotesSections(
            summary_markdown=markdown_text[: match.start()].strip(),
            transcript_markdown=markdown_text[match.end() :].strip(),
            full_markdown=markdown_text,
        )
    return NotesSections(
        summary_markdown=markdown_text.strip(),
        transcript_markdown="",
        full_markdown=markdown_text,
    )


def _build_search_pattern(
    find_text: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> re.Pattern[str]:
    escaped = re.escape(find_text)
    pattern_str = rf"(?<!\w){escaped}(?!\w)" if whole_word else escaped
    flags = 0 if case_sensitive else re.IGNORECASE
    return re.compile(pattern_str, flags)


def count_note_matches(
    text: str,
    find_text: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> int:
    """Count occurrences of ``find_text`` inside ``text`` with optional matching rules.

    Args:
        text: Document text to search.
        find_text: Literal substring to count.
        case_sensitive: Whether matching should respect letter case.
        whole_word: Whether matches must align to Unicode word boundaries.

    Returns:
        Number of non-overlapping matches (``0`` when ``find_text`` is empty).
    """
    if not find_text:
        return 0
    pattern = _build_search_pattern(
        find_text,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
    )
    return len(pattern.findall(text))


def replace_in_notes_file(
    notes_path: Path,
    find_text: str,
    replace_text: str,
    *,
    case_sensitive: bool = False,
    whole_word: bool = False,
) -> ReplaceResult:
    """Perform a literal, atomic Find & Replace on an existing ``*_notes.md`` file.

    Only rewrites the file on disk when at least one match is replaced, using a
    temporary file and ``os.replace`` so notes are never left truncated.

    Args:
        notes_path: Path to the target Markdown notes file.
        find_text: Literal text to locate.
        replace_text: Literal replacement string (backslashes preserved safely).
        case_sensitive: Whether matching should respect letter case.
        whole_word: Whether matches must align to Unicode word boundaries.

    Returns:
        ``ReplaceResult`` with replacement count, updated content, and split sections.

    Raises:
        DnDScribeError: If ``notes_path`` is missing or reading/writing fails.
    """
    if not notes_path.is_file():
        raise DnDScribeError(
            f"Notes file not found: '{notes_path}'",
            user_message=f"Notes file not found: {notes_path.name}",
        )

    try:
        content = notes_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DnDScribeError(
            f"Failed to read notes file '{notes_path}': {exc}",
            user_message=f"Unable to read '{notes_path.name}': {exc}",
        ) from exc

    if not find_text:
        return ReplaceResult(
            replacements=0,
            content=content,
            sections=split_notes_sections(content),
        )

    pattern = _build_search_pattern(
        find_text,
        case_sensitive=case_sensitive,
        whole_word=whole_word,
    )
    updated, count = pattern.subn(lambda _match: replace_text, content)

    if count > 0:
        try:
            _write_text_atomically(notes_path, updated)
        except OSError as exc:
            raise DnDScribeError(
                f"Failed to save notes file '{notes_path}': {exc}",
                user_message=f"Unable to save '{notes_path.name}': {exc}",
            ) from exc

    return ReplaceResult(
        replacements=count,
        content=updated,
        sections=split_notes_sections(updated),
    )


def _is_target_subsection(heading_text: str) -> bool:
    lowered = heading_text.strip().casefold()
    return any(keyword in lowered for keyword in _TARGET_SUBSECTION_KEYWORDS)


def _clean_candidate_term(raw: str) -> str:
    cleaned = _PAREN_PATTERN.sub("", raw)
    cleaned = cleaned.strip().rstrip(":-–—,. ").lstrip("-–—* ")
    cleaned = _WHITESPACE_PATTERN.sub(" ", cleaned).strip()
    return cleaned


def _parse_glossary_terms(glossary: str) -> list[str]:
    return [part.strip() for part in _GLOSSARY_SPLIT_PATTERN.split(glossary) if part.strip()]


def extract_glossary_suggestions(
    summary_markdown: str,
    existing_glossary: str = "",
    party_members: Sequence[PartyMemberLike] = (),
    *,
    max_suggestions: int = 20,
) -> list[str]:
    """Extract candidate NPC, location, faction, and deity names from a summary offline.

    Scans Markdown and bolded subsections matching English or Italian entity
    headings, deduplicates against the existing glossary and active party roster,
    and returns up to ``max_suggestions`` clean proper-noun candidates without
    making any external API calls.

    Args:
        summary_markdown: Structured session summary Markdown text.
        existing_glossary: Already-saved campaign glossary string.
        party_members: Active table participants (player & character names excluded).
        max_suggestions: Maximum number of suggested terms to return.

    Returns:
        Ordered list of unique candidate canonical names.
    """
    if not summary_markdown.strip() or max_suggestions <= 0:
        return []

    excluded: set[str] = {term.casefold() for term in _parse_glossary_terms(existing_glossary)}
    for member in party_members:
        if member.player_name.strip():
            excluded.add(member.player_name.strip().casefold())
        if member.character_name.strip():
            excluded.add(member.character_name.strip().casefold())

    seen: set[str] = set()
    suggestions: list[str] = []
    in_target_section = False

    for line in summary_markdown.splitlines():
        md_heading = _MD_HEADING_PATTERN.match(line.strip())
        if md_heading:
            in_target_section = _is_target_subsection(md_heading.group(1))
            continue

        bold_heading = _BOLD_SUBSECTION_PATTERN.match(line)
        if bold_heading:
            in_target_section = _is_target_subsection(bold_heading.group(1))
            continue

        if not in_target_section:
            continue

        bullet_match = _BOLD_BULLET_LEAD_PATTERN.match(line)
        if not bullet_match:
            continue

        candidate = _clean_candidate_term(bullet_match.group(1))
        if not candidate:
            continue
        if len(candidate) < 2 or len(candidate) > 45:
            continue
        if len(candidate.split()) > 4:
            continue

        key = candidate.casefold()
        if key in _GENERIC_TERM_STOPWORDS or key in excluded or key in seen:
            continue

        seen.add(key)
        suggestions.append(candidate)
        if len(suggestions) >= max_suggestions:
            break

    return suggestions


def merge_glossary_terms(existing_glossary: str, new_terms: Sequence[str]) -> str:
    """Merge new canonical terms into a campaign glossary while preserving style.

    Preserves newline-separated formatting if ``existing_glossary`` already uses
    multiple lines; otherwise joins entries with ``", "``. Deduplicates terms
    case-insensitively.

    Args:
        existing_glossary: Current persisted glossary text.
        new_terms: Candidate terms to append.

    Returns:
        Updated glossary text containing unique entries.
    """
    stripped = existing_glossary.strip()
    separator = "\n" if "\n" in stripped else ", "
    merged = _parse_glossary_terms(stripped)
    seen: set[str] = {term.casefold() for term in merged}

    for raw_term in new_terms:
        cleaned = raw_term.strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(cleaned)

    return separator.join(merged)
