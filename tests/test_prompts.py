"""Unit tests for prompt formatting and party roster injection."""

from __future__ import annotations

from src.core.config_manager import PartyMember
from src.core.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    extract_transcript_tail,
    format_party_info,
    render_chunk_prompt,
    render_synthesis_prompt,
    render_system_prompt,
    split_summary_and_transcript,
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


def test_render_system_prompt_replaces_placeholder_safely(
    sample_members: list[PartyMember],
) -> None:
    """render_system_prompt should replace {party_info} and inject output language."""
    template = "Keep JSON example {\"hp\": 10}.\nRoster:\n{party_info}"
    rendered = render_system_prompt(template, sample_members, output_language="Italian")
    assert "{\"hp\": 10}" in rendered
    assert "- Denis: Resner" in rendered
    assert "{party_info}" not in rendered
    assert "Italian" in rendered


def test_render_system_prompt_without_placeholder_appends_roster(
    sample_members: list[PartyMember],
) -> None:
    """Templates omitting {party_info} should still receive the formatted roster."""
    rendered = render_system_prompt("Summarize this session.", sample_members)
    assert rendered.startswith("Summarize this session.")
    assert "Table Participants:" in rendered
    assert "- Gianluca: Dungeon Master (DM)" in rendered


def test_render_blank_template_falls_back_to_default(
    sample_members: list[PartyMember],
) -> None:
    """Blank templates should fall back to DEFAULT_SYSTEM_PROMPT."""
    rendered = render_system_prompt("   ", sample_members)
    assert "Structured Session Summary" in rendered
    assert "{party_info}" in DEFAULT_SYSTEM_PROMPT
    assert "- Denis: Resner" in rendered


def test_split_summary_extract_tail_and_chunk_prompts(
    sample_members: list[PartyMember],
) -> None:
    """Chunk prompts should include conditional off-topic overlap rules and tail lines."""
    raw = (
        "## 1. Structured Session Summary\n- Entered the crypt.\n\n"
        "## 2. Cleaned Diarized Transcript\n"
        "**[Gianluca - DM]:** The iron door creaks open.\n"
        "**[Denis / Resner]:** I raise my shield.\n"
    )
    summary, transcript = split_summary_and_transcript(raw)
    assert "Entered the crypt." in summary
    assert "**[Denis / Resner]:** I raise my shield." in transcript

    tail = extract_transcript_tail(transcript, max_lines=2)
    assert "I raise my shield." in tail

    prompt = render_chunk_prompt(
        DEFAULT_SYSTEM_PROMPT,
        sample_members,
        chunk_index=2,
        total_chunks=3,
        overlap_seconds=60,
        start_label="01:00:00",
        end_label="02:00:00",
        rolling_summary=summary,
        previous_transcript_tail=tail,
    )
    assert "Part 2 of 3" in prompt
    assert "first ~60 seconds" in prompt
    assert "off-topic table chatter" in prompt
    assert "I raise my shield." in prompt

    synth_prompt = render_synthesis_prompt(sample_members, [summary, "Second part summary."])
    assert "Segment 1" in synth_prompt
    assert "Segment 2" in synth_prompt
    assert "Do NOT generate or invent a transcript" in synth_prompt
