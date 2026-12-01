"""UI and finalized-transcript adapters for the same deterministic dispatcher."""

from typing import Annotated, Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from app.domain.commands import CommandResult, command_result
from app.domain.contracts import (
    Action,
    EndCall,
    MuteMicrophone,
    NewConversation,
    SelectApprovedVoice,
    SetTheme,
    ShowHelp,
    UserSettings,
    parse_action,
)
from app.infrastructure.database import UserSetting
from app.services.actions import dispatch_action, dispatch_setting, settings_value
from app.services.commands import handle_finalized_utterance
from app.services.context_operations import ContextOperationError
from app.services.voices import VoiceCatalogError


class ActionSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conversation_id: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=1, max_length=100)
    expected_revision: int = Field(ge=0)
    source: Literal["ui", "transcript"]
    action: Action | None = None
    transcript: str | None = Field(default=None, min_length=1, max_length=500)
    finalized: Literal[True] = True

    @field_validator("action", mode="before")
    @classmethod
    def validate_action(cls, value):
        if value is None:
            return None
        try:
            return parse_action(value)
        except (ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(422, detail={"code": "INVALID_ACTION"}) from exc

    @model_validator(mode="after")
    def one_input(self):
        if self.source == "ui" and (self.action is None or self.transcript is not None):
            raise ValueError("UI_ACTION_REQUIRED")
        if self.source == "transcript" and (self.transcript is None or self.action is not None):
            raise ValueError("FINAL_TRANSCRIPT_REQUIRED")
        return self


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


class NavigationActionResult(BaseModel):
    kind: Literal["ShowConversationHistory", "OpenMemoryExplorer"]
    navigation: Literal["history", "memory_explorer"]


class HandledAction(BaseModel):
    handled: Literal[True]
    result: SettingsActionResult | NavigationActionResult | CommandResult | dict[str, JsonValue]


class UnhandledAction(BaseModel):
    handled: Literal[False]


ActionResponse = Annotated[HandledAction | UnhandledAction, Field(discriminator="handled")]


def register_action_routes(app, database, identity, owned, catalog, approved_voice_ids=None):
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

    @app.post("/v1/actions", response_model=ActionResponse)
    async def submit(body: ActionSubmission, user=Depends(identity), db=Depends(database)):
        await owned(body.conversation_id, user, db)
        if body.source == "transcript":
            # Finalized transcripts go through the same authoritative seam as
            # the worker.  The adapter has one revision on the wire, so it is
            # used for the setting compare-and-set and the context revision.
            command = await handle_finalized_utterance(
                db,
                owner_id=user.id,
                conversation_id=body.conversation_id,
                request_id=body.request_id,
                expected_revision=body.expected_revision,
                settings_revision=body.expected_revision,
                text=body.transcript,
                catalog=catalog,
                approved_voice_ids=approved_voice_ids,
                handlers=app.state.action_handlers,
                secret=app.state.settings.context_proposal_secret or app.state.settings.agent_service_secret,
                ui_classifier=getattr(app.state, "ui_classifier", None),
                temporary_memory_producer=app.state.settings.temporary_memory_producer_enabled,
                tones_enabled=app.state.settings.persona_enabled,
            )
            if command is None:
                return {"handled": False}
            return {"handled": True, "result": command}
        action = body.action
        if isinstance(action, SetTheme):
            # Browser-local presentation: no conversation dispatch and no write.
            return {
                "handled": True,
                "result": command_result(request_id=body.request_id, action=action, theme=action.theme),
            }
        try:
            if isinstance(action, SelectApprovedVoice):
                # Preferences have exactly one writer, even when submitted from a conversation.
                result = await dispatch_setting(
                    db,
                    owner_id=user.id,
                    request_id=body.request_id,
                    expected_revision=body.expected_revision,
                    action=action,
                    catalog=catalog,
                    approved_voice_ids=approved_voice_ids,
                )
                return {"handled": True, "result": result}
            result = await dispatch_action(
                db,
                owner_id=user.id,
                conversation_id=body.conversation_id,
                request_id=body.request_id,
                expected_revision=body.expected_revision,
                action=action,
                handlers=app.state.action_handlers,
            )
            if isinstance(action, (EndCall, MuteMicrophone, NewConversation, ShowHelp)):
                result = command_result(request_id=body.request_id, action=action)
        except (VoiceCatalogError, ContextOperationError) as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        return {"handled": True, "result": result}
