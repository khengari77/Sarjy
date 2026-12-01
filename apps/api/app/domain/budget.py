"""Pure, conservative development reservations, never invoice totals."""

from collections.abc import Iterable, Mapping
from datetime import datetime
from zoneinfo import ZoneInfo

OPENAI_DAILY_MICRO_USD = 1_000_000
OPENAI_REQUEST_MICRO_USD = 20_000
DEEPGRAM_DAILY_CHARACTERS = 50_000
DEEPSEEK_DAILY_MICRO_USD = 250_000
JEV_DAILY_REQUESTS = 2000
# One small-model pass per finalized reply, capped independently of every other provider.
MEMORY_PRODUCER_DAILY_UNITS = 1000
# Peak-price bound derived from 16,384 input tokens plus the tier-5 output cap.
DEEPSEEK_MAX_INPUT_TOKENS = 16_384
DEEPSEEK_MAX_OUTPUT_TOKENS = 1_024
DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION = 300_000
DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION = 1_200_000


def deepseek_reservation_micro_usd(
    input_tokens: int = DEEPSEEK_MAX_INPUT_TOKENS, output_tokens: int = DEEPSEEK_MAX_OUTPUT_TOKENS
) -> int:
    input_cost = input_tokens * DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION
    output_cost = output_tokens * DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION
    return (input_cost + output_cost + 999_999) // 1_000_000


# Peak price of a prompt token served from DeepSeek's cache (deepseek-flash, published price list, 1 Dec 2026).
DEEPSEEK_PEAK_CACHE_HIT_MICRO_USD_PER_MILLION = 6_000


def deepseek_cost_micro_usd(calls: Iterable[Mapping[str, int]]) -> int:
    """What a turn's model calls cost at peak prices, from the token counts the provider reported; rounded up.

    ``cached`` is the part of ``prompt`` served from the provider's cache. A call that does not report it is
    priced fully at the input price, and off-peak hours cost half, so this never understates a reported call.
    """
    total = 0
    for call in calls:
        prompt = max(0, int(call.get("prompt", 0)))
        completion = max(0, int(call.get("completion", 0)))
        cached = min(prompt, max(0, int(call.get("cached", 0))))
        total += (prompt - cached) * DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION
        total += cached * DEEPSEEK_PEAK_CACHE_HIT_MICRO_USD_PER_MILLION
        total += completion * DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION
    return (total + 999_999) // 1_000_000


DEEPSEEK_MINIMUM_REQUEST_MICRO_USD = deepseek_reservation_micro_usd()
DEEPSEEK_REQUEST_MICRO_USD = 7_000
# The serialized request's size guard, in UTF-8 bytes. It must stay above a full context budget
# (domain/context.DEFAULT_MAX_CHARS) of 4-byte text, plus the largest tool result and every tool schema
# (measured at about 157 KB); tests/test_request_bounds.py pins this (#95). It is independent of
# DEEPSEEK_MAX_INPUT_TOKENS, which only sizes the global-ledger reservation.
DEEPSEEK_MAX_REQUEST_BYTES = 192_000


def budget_day(now: datetime) -> str:
    if now.tzinfo is None:
        raise ValueError("An aware timestamp is required")
    return now.astimezone(ZoneInfo("Africa/Tripoli")).date().isoformat()
