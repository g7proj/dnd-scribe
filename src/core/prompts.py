"""Default system prompt template and party roster formatting utilities."""

from collections.abc import Sequence
from typing import Protocol

PARTY_INFO_PLACEHOLDER: str = "{party_info}"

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
