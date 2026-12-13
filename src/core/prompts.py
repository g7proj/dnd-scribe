"""Default system prompt template and party roster formatting utilities."""

import re
from collections.abc import Sequence
from typing import Protocol

PARTY_INFO_PLACEHOLDER: str = "{party_info}"
_TRANSCRIPT_HEADING_PATTERN = re.compile(
    r"^(#{1,3}\s+(?:\d+\.\s*)?.*transcript.*)$",
    re.IGNORECASE | re.MULTILINE,
)

DEFAULT_SYSTEM_PROMPT: str = """\
Analyze this Dungeons & Dragons (TTRPG) session audio recording and produce clean, \
well-structured Markdown notes suitable for importing into NotebookLM.

Table Participants:
{party_info}

Complete both sections below using clear, idiomatic Markdown:

## 1. Structured Session Summary
- **Chronological Key Events:** Organize major plot developments scene by scene.
- **NPCs Encountered:** List each NPC's name, role, attitude toward the party, \
and key statements or requests.
- **Locations Explored:** Describe places visited, notable environmental details, and hazards.
- **Quests, Clues & Mysteries:** Summarize new leads, active objectives, and resolved threads.
- **Loot, Magic Items & Rewards:** Record treasure, equipment, gold, and story rewards acquired.

## 2. Cleaned Diarized Transcript
- Transcribe relevant dialogue and in-game actions, attributing each line to the speaker \
(for example, `**[Player / Character]:**` or `**[Player - DM]:**`).
- Omit technical pauses, off-topic table chatter, and repetitive dice arithmetic, while \
preserving all roleplay, tactical decisions, DM descriptions, and consequential roll outcomes.
"""


class PartyMemberLike(Protocol):
    """Structural interface representing a table participant for prompt rendering."""

    @property
    def player_name(self) -> str: ...

    @property
    def character_name(self) -> str: ...

    @property
    def role_or_class(self) -> str: ...

    @property
    def is_dm(self) -> bool: ...


def format_party_info(members: Sequence[PartyMemberLike]) -> str:
    """Format party members into a Markdown bullet list for prompt injection.

    Args:
        members: Ordered sequence of table participants.

    Returns:
        Formatted Markdown list, or a fallback line when no members are configured.
    """
    lines: list[str] = []
    for member in members:
        player = member.player_name.strip()
        if not player:
            continue

        character = member.character_name.strip()
        role = member.role_or_class.strip()

        if member.is_dm:
            role_label = f"Dungeon Master ({role})" if role else "Dungeon Master (DM)"
            if character and character.lower() not in {"dm", "dungeon master"}:
                lines.append(f"- {player}: {character} — {role_label}")
            else:
                lines.append(f"- {player}: {role_label}")
        else:
            details: list[str] = []
            if character:
                details.append(character)
            if role:
                details.append(f"({role})" if character else role)
            suffix = " ".join(details) if details else "Player Character"
            lines.append(f"- {player}: {suffix}")

    if not lines:
        return "- No specific party roster provided; identify speakers by context."

    return "\n".join(lines)


def render_system_prompt(template: str, members: Sequence[PartyMemberLike]) -> str:
    """Inject formatted party information into a system prompt template.

    Uses literal string replacement on ``{party_info}`` so unrelated curly braces
    in user-customized prompts never raise formatting exceptions.

    Args:
        template: Prompt template string, typically containing ``{party_info}``.
        members: Party roster to inject.

    Returns:
        Rendered prompt ready to send to Gemini.
    """
    base = template.strip() or DEFAULT_SYSTEM_PROMPT
    party_block = format_party_info(members)
    if PARTY_INFO_PLACEHOLDER in base:
        return base.replace(PARTY_INFO_PLACEHOLDER, party_block)
    return f"{base}\n\nTable Participants:\n{party_block}"


def split_summary_and_transcript(markdown_text: str) -> tuple[str, str]:
    """Split generated session Markdown into summary and transcript sections.

    Args:
        markdown_text: Raw Markdown output from Gemini for a single chunk.

    Returns:
        Tuple of ``(summary_section, transcript_section)``. If no transcript heading is
        detected, ``transcript_section`` is an empty string.
    """
    cleaned = markdown_text.strip()
    if not cleaned:
        return ("", "")

    match = _TRANSCRIPT_HEADING_PATTERN.search(cleaned)
    if not match:
        return (cleaned, "")

    summary_part = cleaned[: match.start()].strip()
    transcript_part = cleaned[match.end() :].strip()
    return (summary_part, transcript_part)


def extract_transcript_tail(
    transcript_text: str,
    *,
    max_lines: int = 8,
    max_chars: int = 1200,
) -> str:
    """Extract the trailing dialogue lines from a transcript for overlap continuity.

    Args:
        transcript_text: Cleaned diarized transcript text from the preceding chunk.
        max_lines: Maximum number of trailing non-empty lines to retain.
        max_chars: Maximum character length of the returned snippet.

    Returns:
        Compact trailing dialogue excerpt, or an empty string if none is available.
    """
    lines = [
        line.strip()
        for line in transcript_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not lines:
        return ""

    tail = "\n".join(lines[-max_lines:])
    if len(tail) > max_chars:
        tail = tail[-max_chars:].lstrip()
    return tail


def render_chunk_prompt(
    template: str,
    members: Sequence[PartyMemberLike],
    *,
    chunk_index: int,
    total_chunks: int,
    overlap_seconds: int,
    start_label: str,
    end_label: str,
    rolling_summary: str = "",
    previous_transcript_tail: str = "",
) -> str:
    """Build a chunk-aware prompt preserving speaker continuity and overlap safety.

    Args:
        template: Base system prompt template.
        members: Active party roster.
        chunk_index: 1-based index of the current audio segment.
        total_chunks: Total number of segments in the session.
        overlap_seconds: Audio overlap duration shared with the preceding chunk.
        start_label: Formatted start timestamp for this segment.
        end_label: Formatted end timestamp for this segment.
        rolling_summary: Accumulated summary points from earlier segments.
        previous_transcript_tail: Trailing transcript lines from the prior segment.

    Returns:
        Rendered prompt tailored for the given chunk.
    """
    base = render_system_prompt(template, members)
    sections: list[str] = [
        base,
        (
            f"### Chunk Context (Part {chunk_index} of {total_chunks}, "
            f"Time Range: {start_label} - {end_label})\n"
            "Analyze only this audio segment while keeping names, NPCs, and speaker "
            "attributions consistent with the rest of the session."
        ),
    ]

    if chunk_index > 1:
        continuity_lines: list[str] = ["### Continuity & Overlap Rules"]
        if rolling_summary.strip():
            condensed = rolling_summary.strip()
            if len(condensed) > 3500:
                condensed = condensed[-3500:].lstrip()
            continuity_lines.append(
                "Summary of earlier parts (for entity, NPC, and plot continuity):\n"
                f"{condensed}"
            )

        if previous_transcript_tail.strip():
            continuity_lines.append(
                "Last in-game lines already transcribed at the end of Part "
                f"{chunk_index - 1}:\n{previous_transcript_tail.strip()}"
            )

        continuity_lines.append(
            f"Follow these rules carefully for the first ~{overlap_seconds} seconds "
            f"(which overlap with the end of Part {chunk_index - 1}):\n"
            "1. Use the opening audio to recognize voices, speakers, and scene context.\n"
            "2. If the reference lines above appear in the opening overlap, do NOT repeat "
            "or paraphrase them; begin your new transcript immediately after the last "
            "already-transcribed line.\n"
            "3. If the opening overlap contains only off-topic table chatter (food, breaks, "
            "real-life conversation) and those reference lines are absent from this audio, "
            "ignore the off-topic chatter as usual and begin transcribing from the first "
            "new in-game dialogue or DM narration.\n"
            "4. If new in-game dialogue begins inside the overlap and is NOT included in "
            "the reference lines above, transcribe it completely so no dialogue is lost."
        )
        sections.append("\n\n".join(continuity_lines))

    return "\n\n".join(sections)


def render_synthesis_prompt(
    members: Sequence[PartyMemberLike],
    chunk_summaries: Sequence[str],
) -> str:
    """Build a text-only Map-Reduce prompt to merge per-chunk summaries into one.

    Args:
        members: Active party roster.
        chunk_summaries: Ordered per-chunk summary Markdown blocks.

    Returns:
        Prompt instructing Gemini to produce a unified ``Structured Session Summary``.
    """
    party_block = format_party_info(members)
    joined = "\n\n---\n\n".join(
        f"### Segment {idx}\n{summary.strip()}"
        for idx, summary in enumerate(chunk_summaries, start=1)
        if summary.strip()
    )
    return (
        "You are merging partial Dungeons & Dragons session summaries from consecutive "
        "segments of a single recording into one clean, unified Markdown summary ready "
        "for NotebookLM.\n\n"
        f"Table Participants:\n{party_block}\n\n"
        "Instructions:\n"
        "- Produce ONLY `## 1. Structured Session Summary` with these subsections:\n"
        "  - **Chronological Key Events**\n"
        "  - **NPCs Encountered**\n"
        "  - **Locations Explored**\n"
        "  - **Quests, Clues & Mysteries**\n"
        "  - **Loot, Magic Items & Rewards**\n"
        "- Deduplicate overlapping events, NPCs, and items across segments while keeping "
        "chronological flow.\n"
        "- Do NOT generate or invent a transcript section; transcripts will be appended "
        "separately.\n\n"
        f"Segment Summaries:\n\n{joined}"
    )
