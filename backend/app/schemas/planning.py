from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


class PlanningActionCreate(BaseModel):
    contract_no: str = Field(min_length=1, max_length=100)
    snapshot_date: date
    week_item_id: int | None = None
    action_date: date
    action_type: str = Field(min_length=1, max_length=40)
    result: str | None = None
    comment: str | None = None
    promise_flag: bool = False
    promise_amount: Decimal | None = Field(default=None, gt=0)
    promise_date: date | None = None
    next_action: str | None = None
    next_action_date: date | None = None
    travel_address: str | None = Field(default=None, max_length=512)
    governorate_code: int | None = Field(default=None, ge=1, le=99)
    delegation_code: int | None = Field(default=None, ge=1, le=999)
    client_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    visit_reason: str | None = Field(default=None, max_length=64)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=100)


class PlanningActionUpdate(BaseModel):
    action_date: date | None = None
    action_type: str | None = Field(default=None, min_length=1, max_length=40)
    result: str | None = None
    comment: str | None = None
    travel_address: str | None = Field(default=None, max_length=512)
    governorate_code: int | None = Field(default=None, ge=1, le=99)
    delegation_code: int | None = Field(default=None, ge=1, le=999)
    client_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    visit_reason: str | None = Field(default=None, max_length=64)
    promise_flag: bool | None = None
    promise_amount: Decimal | None = Field(default=None, gt=0)
    promise_date: date | None = None
    next_action: str | None = None
    next_action_date: date | None = None


class ProspectionCreate(BaseModel):
    action_date: date
    action_type: str = Field(pattern=r"^(CONTACTER|VISITER)$")
    visit_type: str = Field(default="PROSPECTION", pattern=r"^(PROSPECTION|EVALUATION)$")
    prospect_name: str | None = Field(default=None, max_length=512)
    prospect_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    prospect_activity: str | None = Field(default=None, max_length=255)
    object: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    governorate_code: int = Field(ge=1, le=99)
    delegation_code: int = Field(ge=1, le=999)
    travel_address: str = Field(min_length=1, max_length=512)
    observations: str | None = Field(default=None, max_length=4000)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=100)


class ProspectionUpdate(BaseModel):
    action_date: date | None = None
    action_type: str | None = Field(default=None, pattern=r"^(CONTACTER|VISITER)$")
    visit_type: str | None = Field(default=None, pattern=r"^(PROSPECTION|EVALUATION)$")
    prospect_name: str | None = Field(default=None, max_length=512)
    prospect_phone: str | None = Field(default=None, min_length=8, max_length=8, pattern=r"^\d{8}$")
    prospect_activity: str | None = Field(default=None, max_length=255)
    object: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=4000)
    governorate_code: int | None = Field(default=None, ge=1, le=99)
    delegation_code: int | None = Field(default=None, ge=1, le=999)
    travel_address: str | None = Field(default=None, min_length=1, max_length=512)
    observations: str | None = Field(default=None, max_length=4000)


class PlanningRulesUpdate(BaseModel):
    config: dict[str, Any]
    comment: str | None = Field(default=None, max_length=500)


class PlanningGenerateRequest(BaseModel):
    snapshot_date: date | None = None
