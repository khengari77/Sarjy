"""The Jev model id and the reservation request a spending owner approves before each Jev call."""

from __future__ import annotations

from typing import Final, Literal

from pydantic import Field

from app.domain.contracts import Contract

JEV_MODEL: Final = "jev-1.14.0"


class ReservationRequest(Contract):
    """The minimum a spending owner needs to approve one bounded request."""

    request_id: str = Field(min_length=1, max_length=100)
    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=100)
    estimated_input_tokens: int = Field(ge=0)
    estimated_output_tokens: int = Field(default=0, ge=0)
    estimated_cost_micro_usd: int = Field(ge=0)
    purpose: Literal["classification", "extraction"] = "classification"
