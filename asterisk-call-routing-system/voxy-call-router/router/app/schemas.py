from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field, field_validator

RuleType = Literal["caller_number", "source_ip", "sip_header", "city", "area"]


class RouteRequest(BaseModel):
    call_id: str = Field(..., min_length=1, max_length=128)
    caller_number: str | None = Field(default=None, max_length=64)
    called_number: str | None = Field(default=None, max_length=64)
    source_ip: str | None = Field(default=None, max_length=64)
    sip_headers: dict[str, str] = Field(default_factory=dict)
    city: str | None = Field(default=None, max_length=128)
    area: str | None = Field(default=None, max_length=128)
    timestamp: dt.datetime | None = None

    @field_validator("sip_headers", mode="before")
    @classmethod
    def _coerce_headers(cls, v):
        if v is None:
            return {}
        return v


class RouteResponse(BaseModel):
    action: Literal["dial", "reject"]
    destination: str
    matched_rule: str
    fallback: str | None = None
    reason: str | None = None


class RuleTimeWindow(BaseModel):
    days: list[Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]] | None = None
    time_start: str | None = Field(default=None, description="HH:MM 24h server local time")
    time_end: str | None = Field(default=None, description="HH:MM 24h server local time")
    header_name: str | None = Field(
        default=None, description="Required when rule_type=sip_header"
    )


class RuleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    rule_type: RuleType
    match_value: str = Field(..., min_length=1, max_length=512)
    destination: str = Field(..., min_length=1, max_length=255)
    fallback_destination: str | None = Field(default=None, max_length=255)
    priority: int = 0
    enabled: bool = True
    days: list[str] | None = None
    time_start: str | None = None
    time_end: str | None = None
    header_name: str | None = None


class RuleUpdate(BaseModel):
    name: str | None = None
    rule_type: RuleType | None = None
    match_value: str | None = None
    destination: str | None = None
    fallback_destination: str | None = None
    priority: int | None = None
    enabled: bool | None = None
    days: list[str] | None = None
    time_start: str | None = None
    time_end: str | None = None
    header_name: str | None = None


class RuleOut(BaseModel):
    id: int
    name: str
    rule_type: str
    match_value: str
    destination: str
    fallback_destination: str | None
    priority: int
    enabled: bool
    extra: dict
    created_at: dt.datetime
    updated_at: dt.datetime

    model_config = {"from_attributes": True}


class CallResultIn(BaseModel):
    call_id: str
    destination: str
    status: Literal["ANSWERED", "BUSY", "NOANSWER", "CONGESTION", "CHANUNAVAIL", "FAILED", "CANCEL"]
