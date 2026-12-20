"""Indicative Paid Tier USD cost estimation for DnD Scribe.

All rates in this module are **indicative public USD per 1M tokens** estimates
used strictly for informational display on the Paid Tier. They are not live
Google Cloud / Gemini billing quotes and are never written into ``*_notes.md``.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, Field

from src.core.gemini_client import TokenUsage

AUDIO_TOKENS_PER_SECOND: int = 32
PROMPT_OVERHEAD_TOKENS: int = 2_500
ESTIMATED_TRANSCRIPT_OUTPUT_TOKENS_PER_SECOND: float = 4.0
ESTIMATED_SUMMARY_OUTPUT_TOKENS: int = 2_000
TOKENS_PER_MILLION: float = 1_000_000.0


class ModelPricing(BaseModel):
    """Indicative public USD pricing rates per 1M tokens for a Gemini model family."""

    audio_input_per_m: float
    text_input_per_m: float
    output_per_m: float
    cached_input_per_m: float
    tier_label: str


class CostEstimate(BaseModel):
    """Indicative USD cost estimate returned for Paid Tier runs."""

    estimated_usd: float
    is_approximate: bool = True
    pricing_tier: str
    breakdown: dict[str, float] = Field(default_factory=dict)


# Indicative public USD per 1M tokens estimates (not live billing quotes).
# Ordered from most specific substring match to least specific so "flash-lite"
# matches before "flash".
MODEL_PRICING_TABLE: tuple[tuple[tuple[str, ...], ModelPricing], ...] = (
    (
        ("flash-lite", "lite"),
        ModelPricing(
            audio_input_per_m=0.30,
            text_input_per_m=0.10,
            output_per_m=0.40,
            cached_input_per_m=0.025,
            tier_label="flash-lite",
        ),
    ),
    (
        ("flash",),
        ModelPricing(
            audio_input_per_m=1.00,
            text_input_per_m=0.30,
            output_per_m=2.50,
            cached_input_per_m=0.075,
            tier_label="flash",
        ),
    ),
    (
        ("pro",),
        ModelPricing(
            audio_input_per_m=1.25,
            text_input_per_m=1.25,
            output_per_m=10.00,
            cached_input_per_m=0.31,
            tier_label="pro",
        ),
    ),
)

# Conservative mid-tier fallback estimate (USD per 1M tokens) when a model ID
# does not match a known family substring (for example, newer codenamed models).
DEFAULT_FALLBACK_PRICING = ModelPricing(
    audio_input_per_m=1.00,
    text_input_per_m=0.50,
    output_per_m=3.00,
    cached_input_per_m=0.125,
    tier_label="standard",
)


def resolve_model_pricing(model_id: str) -> tuple[ModelPricing, bool]:
    """Resolve indicative pricing rates for a Gemini model identifier.

    Args:
        model_id: Gemini model identifier (with or without ``models/`` prefix).

    Returns:
        Tuple of ``(pricing, is_fallback_match)`` where ``is_fallback_match`` is
        ``True`` when ``DEFAULT_FALLBACK_PRICING`` was selected.
    """
    normalized = model_id.strip().lower()
    for keywords, pricing in MODEL_PRICING_TABLE:
        if any(keyword in normalized for keyword in keywords):
            return pricing, False
    return DEFAULT_FALLBACK_PRICING, True


def estimate_preflight_cost(
    pending_items: Sequence[tuple[float, int]],
    *,
    model_id: str,
    summary_model_id: str = "",
    is_free_tier: bool = True,
) -> CostEstimate | None:
    """Estimate indicative USD cost for pending recordings before a Paid Tier run.

    Args:
        pending_items: Sequence of ``(duration_seconds, estimated_chunks)`` tuples
            for pending (non-skipped) recordings.
        model_id: Phase 1 transcription Gemini model identifier.
        summary_model_id: Optional Phase 2 summary model identifier (defaults to
            ``model_id`` when empty).
        is_free_tier: When ``True``, returns ``None`` so cost estimates remain
            hidden on the Free Tier.

    Returns:
        ``CostEstimate`` rounded to 4 decimal places, or ``None`` on Free Tier or
        when no pending items have positive known durations.
    """
    if is_free_tier:
        return None

    valid_items = [
        (float(duration), max(1, int(chunks)))
        for duration, chunks in pending_items
        if duration > 0.0
    ]
    if not valid_items:
        return None

    p1_pricing, _ = resolve_model_pricing(model_id)
    p2_pricing, _ = resolve_model_pricing(summary_model_id.strip() or model_id)

    p1_in = 0.0
    p1_out = 0.0
    p2_in = 0.0
    p2_out = 0.0

    for duration, chunks in valid_items:
        p1_in += (
            (duration * AUDIO_TOKENS_PER_SECOND) / TOKENS_PER_MILLION
        ) * p1_pricing.audio_input_per_m + (
            (chunks * PROMPT_OVERHEAD_TOKENS) / TOKENS_PER_MILLION
        ) * p1_pricing.text_input_per_m
        p1_out_tokens = duration * ESTIMATED_TRANSCRIPT_OUTPUT_TOKENS_PER_SECOND
        p1_out += (p1_out_tokens / TOKENS_PER_MILLION) * p1_pricing.output_per_m
        p2_in += (
            (p1_out_tokens + PROMPT_OVERHEAD_TOKENS) / TOKENS_PER_MILLION
        ) * p2_pricing.text_input_per_m
        p2_out += (ESTIMATED_SUMMARY_OUTPUT_TOKENS / TOKENS_PER_MILLION) * p2_pricing.output_per_m

    total_usd = p1_in + p1_out + p2_in + p2_out
    tier = (
        p1_pricing.tier_label
        if p2_pricing.tier_label == p1_pricing.tier_label
        else f"{p1_pricing.tier_label}+{p2_pricing.tier_label}"
    )
    return CostEstimate(
        estimated_usd=round(total_usd, 4),
        is_approximate=True,
        pricing_tier=tier,
        breakdown={
            "phase1_input": round(p1_in, 4),
            "phase1_output": round(p1_out, 4),
            "phase2_input": round(p2_in, 4),
            "phase2_output": round(p2_out, 4),
        },
    )


def estimate_actual_cost(
    usage: TokenUsage,
    *,
    model_id: str,
    is_free_tier: bool = True,
) -> CostEstimate | None:
    """Estimate indicative USD cost from reported Gemini ``TokenUsage`` totals.

    Because aggregated session usage blends Phase 1 audio prompts and Phase 2
    text prompts, uncached prompt tokens are priced conservatively using
    ``audio_input_per_m`` and marked ``is_approximate=True``.

    Args:
        usage: Token usage metrics reported by Gemini.
        model_id: Gemini model identifier used for the run.
        is_free_tier: When ``True``, returns ``None`` so cost estimates remain
            hidden on the Free Tier.

    Returns:
        ``CostEstimate`` rounded to 4 decimal places, or ``None`` on Free Tier or
        when ``usage.total_tokens <= 0``.
    """
    if is_free_tier or usage.total_tokens <= 0:
        return None

    pricing, _ = resolve_model_pricing(model_id)
    prompt_tokens = max(0, usage.prompt_tokens)
    cached_tokens = min(max(0, usage.cached_tokens), prompt_tokens)
    uncached_prompt = max(0, prompt_tokens - cached_tokens)
    output_tokens = max(0, usage.candidates_tokens) + max(0, usage.thoughts_tokens)

    input_cost = (uncached_prompt / TOKENS_PER_MILLION) * pricing.audio_input_per_m
    cached_cost = (cached_tokens / TOKENS_PER_MILLION) * pricing.cached_input_per_m
    output_cost = (output_tokens / TOKENS_PER_MILLION) * pricing.output_per_m
    total_usd = input_cost + cached_cost + output_cost

    return CostEstimate(
        estimated_usd=round(total_usd, 4),
        is_approximate=True,
        pricing_tier=pricing.tier_label,
        breakdown={
            "input": round(input_cost, 4),
            "cached_input": round(cached_cost, 4),
            "output": round(output_cost, 4),
        },
    )
