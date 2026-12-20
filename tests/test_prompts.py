"""Unit tests for 2-phase prompt formatting and party roster injection."""

from __future__ import annotations

from src.core.config_manager import PartyMember
from src.core.prompts import (
    DEFAULT_CHUNK_PROMPT,
    DEFAULT_SUMMARY_PROMPT,
    clean_chunk_transcript,
    clean_summary_markdown,
    extract_transcript_from_notes,
    extract_transcript_tail,
    format_party_info,
    render_chunk_prompt,
    render_prompt_template,
    render_summary_prompt,
    strip_chunk_artifacts,
)


def test_format_party_info_with_members(sample_members: list[PartyMember]) -> None:
    """Formatted party info should include DM and player character details."""
    formatted = format_party_info(sample_members)
    assert "- Gianluca: Dungeon Master (DM)" in formatted
    assert "- Denis: Resner" in formatted
    assert "- Zac: Speranza" in formatted


def test_format_party_info_empty_returns_fallback() -> None:
    """Empty rosters should produce a clear fallback instruction."""
    formatted = format_party_info([])
    assert "No specific party roster provided" in formatted


def test_render_prompt_template_replaces_placeholders_safely(
    sample_members: list[PartyMember],
) -> None:
    """render_prompt_template should replace {party_info} and inject output language."""
    template = 'Keep JSON example {"hp": 10}.\nRoster:\n{party_info}'
    rendered = render_prompt_template(template, sample_members, output_language="Italian")
    assert '{"hp": 10}' in rendered
    assert "- Denis: Resner" in rendered
    assert "{party_info}" not in rendered
    assert "Italian" in rendered


def test_render_prompt_template_without_placeholder_appends_roster(
    sample_members: list[PartyMember],
) -> None:
    """Templates omitting {party_info} should still receive the formatted roster."""
    rendered = render_prompt_template("Transcribe this session.", sample_members)
    assert rendered.startswith("Transcribe this session.")
    assert "Table Participants:" in rendered
    assert "- Gianluca: Dungeon Master (DM)" in rendered


def test_render_blank_template_falls_back_to_default(
    sample_members: list[PartyMember],
) -> None:
    """Blank templates should fall back to the provided default prompt."""
    rendered = render_prompt_template(
        "   ",
        sample_members,
        fallback_template=DEFAULT_CHUNK_PROMPT,
    )
    assert "diarized transcript" in rendered
    assert "{party_info}" in DEFAULT_CHUNK_PROMPT
    assert "{party_info}" in DEFAULT_SUMMARY_PROMPT
    assert "- Denis: Resner" in rendered


def test_clean_helpers_extract_tail_and_2phase_prompts(
    sample_members: list[PartyMember],
) -> None:
    """Phase 1 chunk prompts and Phase 2 summary prompts should render cleanly."""
    raw_chunk = (
        "## 2. Cleaned Diarized Transcript\n\n"
        "**[Gianluca - DM]:** The iron door creaks open.\n"
        "**[Denis / Resner]:** I raise my shield.\n"
    )
    cleaned_transcript = clean_chunk_transcript(raw_chunk)
    assert not cleaned_transcript.startswith("## ")
    assert "**[Denis / Resner]:** I raise my shield." in cleaned_transcript

    tail = extract_transcript_tail(cleaned_transcript, max_lines=2)
    assert "I raise my shield." in tail

    chunk_prompt = render_chunk_prompt(
        DEFAULT_CHUNK_PROMPT,
        sample_members,
        chunk_index=2,
        total_chunks=3,
        overlap_seconds=60,
        start_label="01:00:00",
        end_label="02:00:00",
        previous_transcript_tail=tail,
    )
    assert "Part 2 of 3" in chunk_prompt
    assert "first ~60 seconds" in chunk_prompt
    assert "off-topic table chatter" in chunk_prompt
    assert "I raise my shield." in chunk_prompt

    summary_prompt = render_summary_prompt(
        DEFAULT_SUMMARY_PROMPT,
        sample_members,
        cleaned_transcript,
        output_language="English",
    )
    assert "Structured Session Summary" in summary_prompt
    assert "Full Diarized Session Transcript" in summary_prompt
    assert "I raise my shield." in summary_prompt

    cleaned_summary = clean_summary_markdown(
        "## 1. Structured Session Summary\n- Entered crypt.\n\n"
        "## 2. Cleaned Diarized Transcript\nExtra"
    )
    assert "Entered crypt." in cleaned_summary
    assert "Cleaned Diarized Transcript" not in cleaned_summary


def test_strip_chunk_artifacts_removes_boundary_markers_only() -> None:
    """strip_chunk_artifacts should strip leading/trailing rules and part footers."""
    noisy_chunk = (
        "\n---\n"
        "*Inizio seconda parte (01:00:00 - 02:00:00)*\n\n"
        "**[Denis / Resner]:** We open the chest.\n"
        "---\n"
        "**[Gianluca - DM]:** Inside lies a ruby.\n\n"
        "---\n"
        "*Fine prima parte (00:00 - 01:00:00)*\n"
        "*End of part 1*\n"
    )
    cleaned = strip_chunk_artifacts(noisy_chunk)
    assert cleaned == (
        "**[Denis / Resner]:** We open the chest.\n"
        "---\n"
        "**[Gianluca - DM]:** Inside lies a ruby."
    )


def test_campaign_glossary_injection_and_empty_omission(
    sample_members: list[PartyMember],
) -> None:
    """Glossary block should appear when non-empty and be cleanly omitted when blank."""
    without_glossary = render_chunk_prompt(
        DEFAULT_CHUNK_PROMPT,
        sample_members,
        campaign_glossary="   ",
    )
    assert "{campaign_glossary}" not in without_glossary
    assert "Campaign Glossary" not in without_glossary

    with_glossary = render_chunk_prompt(
        DEFAULT_CHUNK_PROMPT,
        sample_members,
        campaign_glossary="Osgel, Tirin, Lathander",
    )
    assert "Campaign Glossary / Canonical Names" in with_glossary
    assert "Osgel, Tirin, Lathander" in with_glossary

    custom_summary = render_summary_prompt(
        "Summarize cleanly.\n{party_info}\n{output_language}",
        sample_members,
        "**[Denis / Resner]:** Hail!",
        campaign_glossary="Osgel",
    )
    assert "Campaign Glossary / Canonical Names" in custom_summary
    assert "Osgel" in custom_summary


def test_extract_transcript_from_notes() -> None:
    """extract_transcript_from_notes should return intact body or empty if missing."""
    notes = (
        "## 1. Structured Session Summary\n- Old summary.\n\n"
        "## 2. Cleaned Diarized Transcript\n\n"
        "**[Denis / Resner]:** Exact line 1.\n"
        "**[Zac / Speranza]:** Exact line 2.\n"
    )
    extracted = extract_transcript_from_notes(notes)
    assert extracted == (
        "**[Denis / Resner]:** Exact line 1.\n"
        "**[Zac / Speranza]:** Exact line 2."
    )
    assert extract_transcript_from_notes("## 1. Summary Only\nNo transcript.") == ""
