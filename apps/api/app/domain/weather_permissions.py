"""Weather permission decisions (D2.8).

Pure policy. The model picks the city (and its country) from the conversation:
a city the user named in an earlier turn, the one Sarjy offered and the user
accepted, or a misheard name the model corrected. That choice is allowed.

The privacy guard stays: a location from a memory the user excluded or hid
is never looked up unless the user names that city again in the current
turn. (A deleted memory is erased: its text is blanked, so it carries no
location left to match.) When the turn's snapshot carries no location evidence at all
(a turn compiled before the policy existed), exclusions are unknown, so only
an explicitly named city is allowed. The imperative shell performs the actual
boundary call only after this decision.

Every refusal and lookup error the model sees carries a short ``message``
telling it what to do next, so it never reports a refusal as an empty lookup.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal

CITY_REQUIRED = "CITY_REQUIRED"
LOCATION_EXCLUDED = "LOCATION_EXCLUDED"
LOCATION_CONTEXT_REQUIRED = "LOCATION_CONTEXT_REQUIRED"

WEATHER_ERROR_MESSAGES: Final[dict[str, str]] = {
    CITY_REQUIRED: "No city was given. Ask the user which city they want the weather for; do not guess one.",
    LOCATION_EXCLUDED: (
        "That place comes from something the user removed from your context, so it cannot be looked up unless they "
        "name it again. Do not say what was removed; ask the user which city they want the weather for."
    ),
    LOCATION_CONTEXT_REQUIRED: "Ask the user to say the city they want the weather for, then call again.",
    "LOCATION_NOT_FOUND": (
        "No place by that name was found. Ask the user to repeat the city and say its country, then call again."
    ),
    "AMBIGUOUS_LOCATION": (
        "Several places match that name. Ask the user which one they mean (the country, or the region if the "
        "country is the same), then call again with the country."
    ),
    "WEATHER_UNAVAILABLE": (
        "The weather service did not answer. Tell the user you could not get the weather right now; do not guess it."
    ),
}
_FALLBACK_MESSAGE = "The weather lookup did not succeed. Tell the user you could not get the weather; do not guess it."
MAX_LISTED_PLACES = 5


@dataclass(frozen=True)
class LocationEvidence:
    memory_id: str
    content: str


@dataclass(frozen=True)
class WeatherDecision:
    allowed: bool
    city: str
    country: str | None
    source: Literal["explicit", "memory", "model"]
    memory_id: str | None = None
    reason: str | None = None


def mentions(text: str, name: str) -> bool:
    """Case-insensitive whole-word match; safe for accented/Arabic names."""
    # Treat a qualified tool argument as the same city as its unqualified name.
    needle = name.split(",", 1)[0].strip()
    if not needle:
        return False
    return re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", text or "", re.IGNORECASE) is not None


def _match(city: str, evidence: Sequence[LocationEvidence]) -> str | None:
    for item in evidence:
        if mentions(item.content, city):
            return item.memory_id
    return None


def decide_weather_request(
    *,
    city: str,
    country: str | None,
    user_text: str,
    included: Sequence[LocationEvidence] = (),
    excluded: Sequence[LocationEvidence] = (),
    evidence_known: bool = True,
) -> WeatherDecision:
    """Allow, or deny, one weather request against the turn's location evidence.

    * a missing city is refused (``CITY_REQUIRED``): the model must ask, never invent one;
    * an explicit city in the current user turn always works;
    * an excluded or hidden memory's city is denied when the model supplies it without the user saying
      it, so a remembered city cannot silently bypass an exclusion;
    * if a city appears in both included and excluded sets, the included wins (explicit allowance overrides
      exclusion);
    * any other city the model chose is allowed (source ``model``), unless the exclusions are unknown
      (``evidence_known`` is false), when it fails closed.
    """
    if not city.split(",", 1)[0].strip():
        return WeatherDecision(False, city, country, "model", reason=CITY_REQUIRED)
    explicit = mentions(user_text, city)
    included_memory = _match(city, included)
    excluded_memory = _match(city, excluded)
    if explicit:
        return WeatherDecision(True, city, country, "explicit", included_memory)
    if excluded_memory is not None and included_memory is None:
        return WeatherDecision(False, city, country, "memory", excluded_memory, LOCATION_EXCLUDED)
    if included_memory is not None:
        return WeatherDecision(True, city, country, "memory", included_memory)
    if not evidence_known:
        return WeatherDecision(False, city, country, "model", reason=LOCATION_CONTEXT_REQUIRED)
    return WeatherDecision(True, city, country, "model")


def weather_error_body(code: str, places: Sequence[str] = ()) -> dict[str, str]:
    """The tool result the model sees for a refusal or a failed lookup: the code and what to do next.

    ``places`` names the candidates of an ambiguous lookup (from the geocoder, never from memory).
    """
    message = WEATHER_ERROR_MESSAGES.get(code, _FALLBACK_MESSAGE)
    listed = [place for place in places if place][:MAX_LISTED_PLACES]
    if listed:
        message = f"{message} Matches: {'; '.join(listed)}."
    return {"error": code, "message": message}


__all__ = [
    "CITY_REQUIRED",
    "LOCATION_CONTEXT_REQUIRED",
    "LOCATION_EXCLUDED",
    "LocationEvidence",
    "WEATHER_ERROR_MESSAGES",
    "WeatherDecision",
    "decide_weather_request",
    "mentions",
    "weather_error_body",
]
