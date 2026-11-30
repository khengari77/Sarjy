"""``/v1/onboarding``: the first-run "Get started" checklist for the signed-in owner."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.domain.onboarding import STEPS
from app.services.onboarding import Onboarding, read, skip, tick


class OnboardingView(BaseModel):
    steps: list[str]
    done: bool
    skipped: bool
    show: bool


def _view(state: Onboarding) -> OnboardingView:
    return OnboardingView(steps=state.steps, done=state.done, skipped=state.skipped, show=state.show)


def onboarding_router(database, identity):
    router = APIRouter()

    @router.get("/v1/onboarding", response_model=OnboardingView)
    async def get_onboarding(user=Depends(identity), db=Depends(database)):
        return _view(await read(db, user.id))

    @router.put("/v1/onboarding/steps/{step}", response_model=OnboardingView)
    async def put_step(step: str, user=Depends(identity), db=Depends(database)):
        """Tick one step; idempotent. Unknown steps are 404 so a typo is never silently accepted."""
        if step not in STEPS:
            raise HTTPException(404, detail={"code": "UNKNOWN_ONBOARDING_STEP"})
        return _view(await tick(db, user.id, step))

    @router.post("/v1/onboarding/skip", response_model=OnboardingView)
    async def post_skip(user=Depends(identity), db=Depends(database)):
        """Hide the checklist for good; idempotent."""
        return _view(await skip(db, user.id))

    return router


__all__ = ["OnboardingView", "onboarding_router"]
