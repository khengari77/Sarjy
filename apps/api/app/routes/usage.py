"""``GET /v1/usage``: the signed-in owner's usage window, for the web meter."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.config import Settings
from app.services.usage import current


class UsageView(BaseModel):
    enabled: bool
    percent_used: int
    resets_at: str | None


def usage_router(database, identity, *, config: Settings):
    router = APIRouter()

    @router.get("/v1/usage", response_model=UsageView)
    async def usage(user=Depends(identity), db=Depends(database)):
        """Percent of the window used and when it resets; a closed or expired window reads 0% with no reset time."""
        if not config.usage_limit_enabled:
            return UsageView(enabled=False, percent_used=0, resets_at=None)
        state = await current(db, user.id, config)
        resets_at = None if state.resets_at is None else datetime.fromtimestamp(state.resets_at, UTC).isoformat()
        return UsageView(enabled=True, percent_used=state.percent_used, resets_at=resets_at)

    return router


__all__ = ["UsageView", "usage_router"]
