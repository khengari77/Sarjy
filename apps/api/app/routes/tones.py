"""``GET /v1/tones``: whether Sarjy's tones are on (PERSONA_ENABLED) and which ones it offers, grouped by wheel sector.

The browser renders exactly this list, so the wheel (app.domain.emotion_wheel) stays the one source of truth.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings
from app.domain.emotion_wheel import TONES, WHEEL


class ToneGroup(BaseModel):
    sector: str
    tones: list[str]


class TonesView(BaseModel):
    enabled: bool
    groups: list[ToneGroup]


def tone_groups() -> list[ToneGroup]:
    """``serious`` first (not on the wheel), then each wheel sector with its kept tones in handout order."""
    groups = [ToneGroup(sector="neutral", tones=["serious"])]
    for sector, second in WHEEL.items():
        kept = [tone for tone in second if tone in TONES]
        if kept:
            groups.append(ToneGroup(sector=sector, tones=kept))
    return groups


def tones_router(identity, *, config: Settings):
    router = APIRouter()

    @router.get("/v1/tones", response_model=TonesView)
    async def tones(_user=Depends(identity)):
        """The offered tones; ``enabled`` is false while the persona is off, and the web then hides the control."""
        return TonesView(enabled=config.persona_enabled, groups=tone_groups() if config.persona_enabled else [])

    return router


__all__ = ["ToneGroup", "TonesView", "tone_groups", "tones_router"]
