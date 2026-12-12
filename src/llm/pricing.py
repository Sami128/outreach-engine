"""List prices behind the cost estimate printed after each run.

Prices are USD per million tokens from Anthropic's public price list, checked
on 2026-12-08. The figure is an estimate: update this table when prices change,
and treat the Anthropic console's billing page as the source of truth.

Cached input is priced apart from fresh input. Reading from the cache costs a
fraction of the input price (the rate differs by model). Writing to it costs
1.25 times the input price for the default five-minute cache, which is the only
kind this app uses.
"""

from __future__ import annotations

from dataclasses import dataclass

from .base import Usage


@dataclass(frozen=True)
class ModelPrice:
    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float


PRICES: dict[str, ModelPrice] = {
    "claude-sonnet-5-5": ModelPrice(
        input_per_mtok=2.00, output_per_mtok=10.00, cache_read_per_mtok=0.10
    ),
    "claude-opus-5-5": ModelPrice(
        input_per_mtok=4.00, output_per_mtok=20.00, cache_read_per_mtok=0.20
    ),
    # Haiku's rates apply to prompts up to 100K tokens; longer prompts cost more.
    "claude-haiku-5-5": ModelPrice(
        input_per_mtok=0.10, output_per_mtok=0.50, cache_read_per_mtok=0.01
    ),
}

# What a rough cost estimate leaves out for a model, in words for the user.
PRICE_NOTES: dict[str, str] = {
    "claude-haiku-5-5": (
        "These rates apply to prompts up to 100K tokens. A long research run goes past "
        "that, so it costs more than shown."
    ),
}

CACHE_WRITE_MULTIPLIER = 1.25  # a five-minute cache write, relative to the input price
WEB_SEARCH_PER_1K = 10.00  # USD per 1,000 searches, on top of tokens
# Web fetch has no per-use fee on the price list: a fetched page is billed as input tokens,
# which the token counts already include.


def price_for(model: str) -> ModelPrice | None:
    """Price for ``model``, also matching a dated id such as ``claude-sonnet-5-5-20260101``."""
    if model in PRICES:
        return PRICES[model]
    matches = [name for name in PRICES if model.startswith(name + "-")]
    return PRICES[max(matches, key=len)] if matches else None


def estimate_cost(model: str, usage: Usage) -> float | None:
    """Estimated USD for ``usage`` on ``model``; ``None`` when the model has no price on file."""
    price = price_for(model)
    if price is None:
        return None
    token_cost = (
        usage.input_tokens * price.input_per_mtok
        + usage.output_tokens * price.output_per_mtok
        + usage.cache_write_tokens * price.input_per_mtok * CACHE_WRITE_MULTIPLIER
        + usage.cache_read_tokens * price.cache_read_per_mtok
    ) / 1_000_000
    search_cost = usage.web_searches * WEB_SEARCH_PER_1K / 1_000
    return token_cost + search_cost
