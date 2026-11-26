from datetime import datetime

from pydantic import BaseModel, Field


class GpDirectoryRowRead(BaseModel):
    source_row: int
    matricule: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    full_name: str
    email: str | None = None
    agency_name: str | None = None
    manager: str | None = None
    position: str | None = None
    source_status: str | None = None
    agent_id: int | None = None
    matched_agent_ids: list[int] = Field(default_factory=list)
    matching_agents: list[dict] = Field(default_factory=list)
    decision: str = "NEW"
    current_values: list[dict] = Field(default_factory=list)
    planned_values: dict = Field(default_factory=dict)
    agency_id: int | None = None
    agency_candidates: list[dict] = Field(default_factory=list)
    match_status: str
    anomaly: str | None = None


class GpDirectoryPreviewRead(BaseModel):
    file_name: str
    sheet_name: str
    total_rows: int = 0
    gp_count: int = 0
    ignored_non_gp_count: int = 0
    new_count: int = 0
    matched_count: int = 0
    changed_count: int = 0
    duplicate_count: int = 0
    invalid_count: int = 0
    ambiguous_count: int = 0
    missing_matricule_count: int = 0
    blocking_anomaly_count: int = 0
    can_confirm: bool = False
    rows: list[GpDirectoryRowRead] = Field(default_factory=list)
    anomalies: list[str] = Field(default_factory=list)
    agency_candidates: dict[str, list[dict]] = Field(default_factory=dict)
    agency_mappings: dict[str, int] = Field(default_factory=dict)
    activated_agent_count: int = 0


class GpDirectoryImportRead(BaseModel):
    id: int
    file_name: str
    imported_at: datetime | None = None
    status: str
    total_rows: int
    gp_count: int
    ignored_non_gp_count: int = 0
    new_count: int
    matched_count: int
    changed_count: int
    duplicate_count: int
    invalid_count: int
    ambiguous_count: int
    missing_matricule_count: int
    model_config = {"from_attributes": True}


class GpDirectoryImportResult(BaseModel):
    import_record: GpDirectoryImportRead
    preview: GpDirectoryPreviewRead
    absent_existing_agents: list[dict] = Field(default_factory=list)
    activated_agent_count: int = 0
    resolved_agency_count: int = 0
    remaining_anomalies: list[str] = Field(default_factory=list)
