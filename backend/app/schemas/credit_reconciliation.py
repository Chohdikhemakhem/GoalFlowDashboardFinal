from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import ImportBatchType


class CreditReconciliationBatchRead(BaseModel):
    id: int
    batch_type: ImportBatchType
    snapshot_date: date
    file_name: str
    row_count: int
    duplicate_contracts: int
    valid: bool


class CreditReconciliationResponse(BaseModel):
    current_batch: dict[str, Any] | None = None
    reference_batch: dict[str, Any] | None = None
    current_valid: bool
    reference_valid: bool
    safety_message: str
    counts: dict[str, int] = Field(default_factory=dict)
    items: list[dict[str, Any]] = Field(default_factory=list)
    total: int
    offset: int
    limit: int
    categories: list[str] = Field(default_factory=list)
