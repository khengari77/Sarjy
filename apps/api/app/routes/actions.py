"""The owner-scoped settings routes: read the settings, and apply one typed settings action."""

from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.contracts import (
    Action,
    UserSettings,
    parse_action,
)
from app.infrastructure.database import UserSetting
from app.services.actions import dispatch_setting, settings_value
from app.services.voices import VoiceCatalogError


class SettingsSubmission(BaseModel):
    """Owner-scoped settings change; no conversation is needed or created."""

    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(min_length=1, max_length=200)
    expected_revision: int = Field(ge=0)
    action: Action

    @field_validator("action", mode="before")
    @classmethod
    def validate_action(cls, value):
        try:
            return parse_action(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(422, detail={"code": "INVALID_ACTION"}) from exc


class SettingsActionResult(BaseModel):
    kind: Literal[
        "AdjustSpeakingSpeed",
        "SetSpeakingSpeed",
        "SelectApprovedVoice",
        "SetCaptionsVisible",
        "SetMemoryMode",
        "SetTone",
    ]
    settings: UserSettings
    changed: bool


def register_action_routes(app, database, identity, catalog, approved_voice_ids=None):
    app.state.action_handlers = {}

    @app.get("/v1/settings", response_model=UserSettings)
    async def get_settings(user=Depends(identity), db=Depends(database)):
        return settings_value(await db.get(UserSetting, user.id)).model_dump(mode="json")

    @app.post("/v1/settings/actions", response_model=SettingsActionResult)
    async def update_settings(body: SettingsSubmission, user=Depends(identity), db=Depends(database)):
        try:
            return await dispatch_setting(
                db,
                owner_id=user.id,
                request_id=body.request_id,
                expected_revision=body.expected_revision,
                action=body.action,
                catalog=catalog,
                approved_voice_ids=approved_voice_ids,
            )
        except VoiceCatalogError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
