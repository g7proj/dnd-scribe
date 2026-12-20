"""Default prompt templates and party roster formatting utilities for 2-phase transcription."""

import re
from collections.abc import Sequence
from typing import Protocol

PARTY_INFO_PLACEHOLDER: str = "{party_info}"
OUTPUT_LANGUAGE_PLACEHOLDER: str = "{output_language}"
CAMPAIGN_GLOSSARY_PLACEHOLDER: str = "{campaign_glossary}"

_LEADING_TRANSCRIPT_HEADING_PATTERN = re.compile(
    r"^\s*#{1,3}\s+(?:\d+\.\s*)?.*transcript.*\n*",
    re.IGNORECASE,
)
TRANSCRIPT_HEADING_PATTERN = re.compile(
    r"^(#{1,3}\s+(?:\d+\.\s*)?.*(?:transcript|trascriz).*)$",
    re.IGNORECASE | re.MULTILINE,
)
_TRANSCRIPT_HEADING_PATTERN = TRANSCRIPT_HEADING_PATTERN
_HORIZONTAL_RULE_PATTERN = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_BOUNDARY_MARKER_PATTERN = re.compile(
    r"^\s*(?:[*_`~\[\(\s]*)"
    r"(?:"
    r"(?:end|fine|inizio|start|beginning)\s+(?:of\s+)?(?:part|parte|segment|segmento|chunk|blocco)\b.*"
    r"|(?:fine|inizio)\s+(?:prima|seconda|terza|quarta|quinta|\d+[ª°a]?)\s+(?:parte|sezione)\b.*"
    r"|(?:part|parte)\s+\d+\s*(?:\([^)]*\))?\s*$"
    r"|(?:continues|continua)\s+(?:in|nella)\s+(?:next|prossima|successiva)\s+(?:part|parte)\b.*"
    r")"
    r"(?:[*_`~\]\)\s]*)$",
    re.IGNORECASE,
)

DEFAULT_CHUNK_PROMPT: str = """\
Transcribe and diarize this Dungeons & Dragons (TTRPG) session audio segment into \
clean, readable Markdown dialogue.

Table Participants:
{party_info}

Output Language:
{output_language}

{campaign_glossary}

Instructions:
- Produce ONLY the cleaned, diarized transcript of in-game dialogue, narration, and \
relevant actions. Do NOT write a session summary, recap, or intro/outro commentary.
- Attribute each line clearly to the speaker (for example, `**[Player / Character]:**` \
or `**[Player - DM]:**`).
- Omit technical pauses, off-topic real-life table chatter, and repetitive dice \
arithmetic, while preserving all roleplay, tactical decisions, DM descriptions, and \
consequential roll outcomes.
- Output ONLY the raw diarized dialogue and narration lines. Do NOT add part headers, \
closing footers, timestamps, markers such as "End of part X" or "Fine prima parte", or \
horizontal rules (`---`) at the beginning or end of your response.
"""

DEFAULT_SUMMARY_PROMPT: str = """\
Analyze the complete Dungeons & Dragons (TTRPG) session transcript below and produce a \
clean, well-structured Markdown session summary.

Table Participants:
{party_info}

Output Language:
{output_language}

{campaign_glossary}

Instructions:
- Produce ONLY `## 1. Structured Session Summary` containing these subsections:
  - **Chronological Key Events:** Organize major plot developments scene by scene.
  - **NPCs Encountered:** List each NPC's name, role, attitude toward the party, \
and key statements or requests.
  - **Locations Explored:** Describe places visited, notable environmental details, \
and hazards.
  - **Quests, Clues & Mysteries:** Summarize new leads, active objectives, and \
resolved threads.
  - **Loot, Magic Items & Rewards:** Record treasure, equipment, gold, and story \
rewards acquired.
- Deduplicate any overlapping details across the session while preserving \
chronological flow.
- Do NOT reproduce or invent a transcript section; the full diarized transcript will \
be appended separately.
"""


class PartyMemberLike(Protocol):
    """Structural interface representing a table participant for prompt rendering."""

    @property
    def player_name(self) -> str: ...

    @property
    def character_name(self) -> str: ...

    @property
    def is_dm(self) -> bool: ...


def format_output_language_instruction(output_language: str) -> str:
    """Format an explicit output language directive for the prompt.

    Args:
        output_language: Target language name (e.g. ``"Italian"``) or ``"auto"``.

    Returns:
        Instruction telling Gemini which language to write notes in.
    """
    cleaned = output_language.strip()
    if not cleaned or cleaned.lower() == "auto":
        return (
            "Write all section headings, summaries, and transcript annotations in the "
            "primary language spoken in the audio recording."
        )
    return (
        f"Write all section headings, summaries, and transcript annotations in "
        f"{cleaned}, while keeping spoken quotes natural."
    )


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

        if member.is_dm:
            if character and character.lower() not in {"dm", "dungeon master"}:
                lines.append(f"- {player}: {character} (DM)")
            else:
                lines.append(f"- {player}: Dungeon Master (DM)")
        else:
            label = character or "Player Character"
            lines.append(f"- {player}: {label}")

    if not lines:
        return "- No specific party roster provided; identify speakers by context."

    return "\n".join(lines)


def format_campaign_glossary(glossary: str) -> str:
    """Format canonical campaign proper nouns into a prompt section.

    Args:
        glossary: User-provided list or notes of NPC, deity, and location names.

    Returns:
        Formatted glossary section, or an empty string when no glossary is provided.
    """
    cleaned = glossary.strip()
    if not cleaned:
        return ""
    return (
        "Campaign Glossary / Canonical Names (use these exact spellings):\n"
        f"{cleaned}"
    )


def render_prompt_template(
    template: str,
    members: Sequence[PartyMemberLike],
    *,
    output_language: str = "auto",
    campaign_glossary: str = "",
    fallback_template: str = DEFAULT_CHUNK_PROMPT,
) -> str:
    """Inject formatted party info, output language, and optional glossary into a template.

    Uses literal string replacement so unrelated curly braces in user-customized
    prompts never raise formatting exceptions.

    Args:
        template: Prompt template string, typically containing ``{party_info}``,
            ``{output_language}``, and optional ``{campaign_glossary}``.
        members: Party roster to inject.
        output_language: Desired Markdown output language or ``"auto"``.
        campaign_glossary: Optional canonical NPC/location/deity names.
        fallback_template: Template to use if ``template`` is blank.

    Returns:
        Rendered prompt string.
    """
    base = template.strip() or fallback_template
    party_block = format_party_info(members)
    language_instruction = format_output_language_instruction(output_language)
    glossary_block = format_campaign_glossary(campaign_glossary)

    if PARTY_INFO_PLACEHOLDER in base:
        rendered = base.replace(PARTY_INFO_PLACEHOLDER, party_block)
    else:
        rendered = f"{base}\n\nTable Participants:\n{party_block}"

    if OUTPUT_LANGUAGE_PLACEHOLDER in rendered:
        rendered = rendered.replace(OUTPUT_LANGUAGE_PLACEHOLDER, language_instruction)
    else:
        rendered = f"{rendered}\n\nOutput Language:\n{language_instruction}"

    if CAMPAIGN_GLOSSARY_PLACEHOLDER in rendered:
        rendered = rendered.replace(CAMPAIGN_GLOSSARY_PLACEHOLDER, glossary_block)
        rendered = re.sub(r"\n{3,}", "\n\n", rendered).strip()
        return rendered

    if glossary_block:
        return f"{rendered}\n\n{glossary_block}"
    return rendered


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
    chunk_index: int = 1,
    total_chunks: int = 1,
    overlap_seconds: int = 60,
    start_label: str = "00:00:00",
    end_label: str = "00:00:00",
    output_language: str = "auto",
    campaign_glossary: str = "",
    previous_transcript_tail: str = "",
) -> str:
    """Build a Phase 1 audio transcription prompt with optional chunk continuity rules.

    Args:
        template: Base chunk diarization prompt template.
        members: Active party roster.
        chunk_index: 1-based index of the current audio segment.
        total_chunks: Total number of segments in the session.
        overlap_seconds: Audio overlap duration shared with the preceding chunk.
        start_label: Formatted start timestamp for this segment.
        end_label: Formatted end timestamp for this segment.
        output_language: Desired Markdown output language or ``"auto"``.
        previous_transcript_tail: Trailing transcript lines from the prior segment.

    Returns:
        Rendered Phase 1 prompt tailored for the given audio segment.
    """
    base = render_prompt_template(
        template,
        members,
        output_language=output_language,
        campaign_glossary=campaign_glossary,
        fallback_template=DEFAULT_CHUNK_PROMPT,
    )
    if total_chunks <= 1:
        return base

    sections: list[str] = [
        base,
        (
            f"### Chunk Context (Part {chunk_index} of {total_chunks}, "
            f"Time Range: {start_label} - {end_label})\n"
            "Transcribe ONLY this audio segment while keeping names, NPCs, and speaker "
            "attributions consistent with the rest of the session."
        ),
    ]

    if chunk_index > 1:
        continuity_lines: list[str] = ["### Continuity & Overlap Rules"]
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


def render_summary_prompt(
    template: str,
    members: Sequence[PartyMemberLike],
    full_transcript: str,
    *,
    output_language: str = "auto",
    campaign_glossary: str = "",
) -> str:
    """Build the Phase 2 text-only prompt to summarize the full merged transcript.

    Args:
        template: Base final summary prompt template.
        members: Active party roster.
        full_transcript: Complete cleaned diarized transcript from Phase 1.
        output_language: Desired Markdown output language or ``"auto"``.
        campaign_glossary: Optional canonical NPC/location/deity names.

    Returns:
        Rendered Phase 2 prompt ready for a single text-only Gemini call.
    """
    base = render_prompt_template(
        template,
        members,
        output_language=output_language,
        campaign_glossary=campaign_glossary,
        fallback_template=DEFAULT_SUMMARY_PROMPT,
    )
    cleaned_transcript = full_transcript.strip() or "(Empty transcript)"
    return f"{base}\n\n### Full Diarized Session Transcript\n\n{cleaned_transcript}"


def _is_boundary_artifact(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True
    return bool(
        _HORIZONTAL_RULE_PATTERN.match(stripped)
        or _BOUNDARY_MARKER_PATTERN.match(stripped)
    )


def strip_chunk_artifacts(transcript_text: str) -> str:
    """Remove leading/trailing separators and part-boundary markers from a chunk.

    Only strips blank lines, horizontal rules (``---``), and part-boundary footers or
    headers from the head and tail of ``transcript_text``, preserving the interior body.

    Args:
        transcript_text: Raw or cleaned transcript text for a single chunk.

    Returns:
        Transcript text with leading and trailing boundary artifacts removed.
    """
    lines = transcript_text.splitlines()
    start = 0
    end = len(lines)

    while start < end and _is_boundary_artifact(lines[start]):
        start += 1
    while end > start and _is_boundary_artifact(lines[end - 1]):
        end -= 1

    return "\n".join(lines[start:end]).strip()


def clean_chunk_transcript(transcript_text: str) -> str:
    """Strip accidental transcript headings and boundary markers from a Phase 1 response."""
    cleaned = transcript_text.strip()
    if not cleaned:
        return ""
    without_heading = _LEADING_TRANSCRIPT_HEADING_PATTERN.sub("", cleaned, count=1).strip()
    return strip_chunk_artifacts(without_heading)


def clean_summary_markdown(summary_text: str) -> str:
    """Ensure Phase 2 output starts cleanly and excludes duplicate transcript sections."""
    cleaned = summary_text.strip()
    if not cleaned:
        return ""
    match = _TRANSCRIPT_HEADING_PATTERN.search(cleaned)
    if match:
        cleaned = cleaned[: match.start()].strip()
    if not cleaned.lstrip().startswith("## "):
        return f"## 1. Structured Session Summary\n\n{cleaned}"
    return cleaned


def extract_transcript_from_notes(markdown_text: str) -> str:
    """Extract the intact transcript body following the diarized transcript heading.

    Args:
        markdown_text: Existing session notes Markdown document.

    Returns:
        Transcript text after the ``Cleaned Diarized Transcript`` heading, or an empty
        string when no matching section is found.
    """
    match = _TRANSCRIPT_HEADING_PATTERN.search(markdown_text)
    if not match:
        return ""
    return markdown_text[match.end() :].strip()
