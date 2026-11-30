"""Pure, conservative development reservations, never invoice totals."""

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
