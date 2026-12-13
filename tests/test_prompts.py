"""Unit tests for prompt formatting and party roster injection."""

from __future__ import annotations

from src.core.config_manager import PartyMember
from src.core.prompts import (
    DEFAULT_SYSTEM_PROMPT,
    format_party_info,
    render_system_prompt,
)


def test_format_party_info_with_members(sample_members: list[PartyMember]) -> None:
    """Formatted party info should include DM and player character details."""
    formatted = format_party_info(sample_members)
    assert "- Gianluca: Dungeon Master (DM)" in formatted
    assert "- Denis: Resner (Paladin)" in formatted
    assert "- Zac: Speranza (Cleric)" in formatted


def test_format_party_info_empty_returns_fallback() -> None:
    """Empty rosters should produce a clear fallback instruction."""
    formatted = format_party_info([])
    assert "No specific party roster provided" in formatted


def test_render_system_prompt_replaces_placeholder_safely(
    sample_members: list[PartyMember],
) -> None:
    """render_system_prompt should replace {party_info} and tolerate other braces."""
    template = "Keep JSON example {\"hp\": 10}.\nRoster:\n{party_info}"
    rendered = render_system_prompt(template, sample_members)
    assert "{\"hp\": 10}" in rendered
    assert "- Denis: Resner (Paladin)" in rendered
    assert "{party_info}" not in rendered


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
    assert "- Denis: Resner (Paladin)" in rendered
