"""Unit tests for indicative Paid Tier USD cost estimation."""

from __future__ import annotations

from src.core.gemini_client import TokenUsage
from src.core.pricing import (
    DEFAULT_FALLBACK_PRICING,
    estimate_actual_cost,
    estimate_preflight_cost,
    resolve_model_pricing,
)


def test_resolve_model_pricing_family_order_and_fallback() -> None:
    """Most specific model families must match before broader ones, with fallback."""
    lite_pricing, lite_fallback = resolve_model_pricing("gemini-2.5-flash-lite")
    assert lite_pricing.tier_label == "flash-lite"
    assert lite_fallback is False

    short_lite, short_lite_fallback = resolve_model_pricing("models/gemini-lite")
    assert short_lite.tier_label == "flash-lite"
    assert short_lite_fallback is False

    flash_pricing, flash_fallback = resolve_model_pricing("gemini-2.5-flash")
    assert flash_pricing.tier_label == "flash"
    assert flash_fallback is False

    pro_pricing, pro_fallback = resolve_model_pricing("gemini-2.5-pro")
    assert pro_pricing.tier_label == "pro"
    assert pro_fallback is False

    fallback_pricing, is_fallback = resolve_model_pricing("gemini-4-hydrogen")
    assert fallback_pricing == DEFAULT_FALLBACK_PRICING
    assert fallback_pricing.tier_label == "standard"
    assert is_fallback is True


def test_estimate_preflight_cost_tier_scaling_and_split_model() -> None:
    """Pre-flight cost must be hidden on Free Tier and scale cleanly on Paid Tier."""
    assert (
        estimate_preflight_cost([(3600.0, 1)], model_id="gemini-2.5-flash", is_free_tier=True)
        is None
    )
    assert (
        estimate_preflight_cost([], model_id="gemini-2.5-flash", is_free_tier=False) is None
    )
    assert (
        estimate_preflight_cost(
            [(0.0, 1), (-10.0, 2)],
            model_id="gemini-2.5-flash",
            is_free_tier=False,
        )
        is None
    )

    short_run = estimate_preflight_cost(
        [(1800.0, 1)],
        model_id="gemini-2.5-flash",
        is_free_tier=False,
    )
    assert short_run is not None
    assert short_run.is_approximate is True
    assert short_run.pricing_tier == "flash"
    assert set(short_run.breakdown) == {
        "phase1_input",
        "phase1_output",
        "phase2_input",
        "phase2_output",
    }
    assert short_run.estimated_usd > 0

    long_run = estimate_preflight_cost(
        [(7200.0, 2)],
        model_id="gemini-2.5-flash",
        is_free_tier=False,
    )
    assert long_run is not None
    assert long_run.estimated_usd > short_run.estimated_usd

    more_chunks = estimate_preflight_cost(
        [(7200.0, 5)],
        model_id="gemini-2.5-flash",
        is_free_tier=False,
    )
    assert more_chunks is not None
    assert more_chunks.breakdown["phase1_input"] > long_run.breakdown["phase1_input"]

    split_run = estimate_preflight_cost(
        [(7200.0, 2)],
        model_id="gemini-2.5-flash",
        summary_model_id="gemini-2.5-pro",
        is_free_tier=False,
    )
    assert split_run is not None
    assert split_run.pricing_tier == "flash+pro"
    assert split_run.breakdown["phase2_input"] > long_run.breakdown["phase2_input"]
    assert split_run.breakdown["phase2_output"] > long_run.breakdown["phase2_output"]


def test_estimate_actual_cost_usage_and_cached_clamping() -> None:
    """Actual cost must account for cached/thinking tokens and stay hidden on Free Tier."""
    usage = TokenUsage(
        prompt_tokens=1_000_000,
        candidates_tokens=100_000,
        thoughts_tokens=50_000,
        cached_tokens=400_000,
        total_tokens=1_150_000,
    )
    assert estimate_actual_cost(usage, model_id="gemini-2.5-flash", is_free_tier=True) is None
    assert (
        estimate_actual_cost(TokenUsage(), model_id="gemini-2.5-flash", is_free_tier=False)
        is None
    )

    estimate = estimate_actual_cost(usage, model_id="gemini-2.5-flash", is_free_tier=False)
    assert estimate is not None
    assert estimate.is_approximate is True
    assert estimate.pricing_tier == "flash"
    # uncached=0.6M * $1.00 = $0.60; cached=0.4M * $0.075 = $0.03; out=0.15M * $2.50 = $0.375
    assert estimate.breakdown == {
        "input": 0.6,
        "cached_input": 0.03,
        "output": 0.375,
    }
    assert estimate.estimated_usd == 1.005

    over_cached = TokenUsage(
        prompt_tokens=100_000,
        candidates_tokens=0,
        thoughts_tokens=0,
        cached_tokens=500_000,
        total_tokens=100_000,
    )
    clamped = estimate_actual_cost(
        over_cached,
        model_id="gemini-2.5-flash",
        is_free_tier=False,
    )
    assert clamped is not None
    assert clamped.breakdown["input"] == 0.0
    assert clamped.breakdown["cached_input"] == 0.0075
    assert clamped.estimated_usd == 0.0075
