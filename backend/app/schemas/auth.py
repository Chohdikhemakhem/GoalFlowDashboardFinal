from datetime import date, datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.enums import UserRole


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserRead(BaseModel):
    id: int
    email: str
    full_name: str
    role: UserRole
    agency_id: int | None = None
    agent_id: int | None = None
    custom_access_profile_id: int | None = None
    is_active: bool
    must_change_password: bool = False

    model_config = {"from_attributes": True}


class UserAdminRead(UserRead):
    temporary_password: str | None = None


class UserCreate(BaseModel):
    email: str
    full_name: str
    role: UserRole
    agency_id: int | None = None
    agent_id: int | None = None
    custom_access_profile_id: int | None = None
    initial_password: str | None = Field(default=None, min_length=12)


class UserUpdate(BaseModel):
    email: str | None = None
    full_name: str | None = None
    role: UserRole | None = None
    agency_id: int | None = None
    agent_id: int | None = None
    custom_access_profile_id: int | None = None
    is_active: bool | None = None


class UserStatusUpdate(BaseModel):
    is_active: bool


class CustomAccessProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    agency_ids: list[int] = Field(min_length=1)


class CustomAccessProfileUpdate(CustomAccessProfileCreate):
    is_active: bool | None = None


class CustomAccessProfileRead(BaseModel):
    id: int
    name: str
    is_active: bool
    agency_ids: list[int]
    agency_names: list[str]
    user_count: int


class LoginResponse(BaseModel):
    user: UserRead
    expires_in_seconds: int


class ActivationTokenRead(BaseModel):
    activation_token: str
    expires_at: datetime
    is_reset: bool = False


class UserProvisionRead(BaseModel):
    user: UserRead
    temporary_password: str | None = None
    generated_password: bool = True


class AgentAccountProvisionRead(BaseModel):
    user_id: int
    email: str
    full_name: str
    agent_id: int
    agency_id: int
    temporary_password: str | None = None
    created: bool = True


class AgentAccountProvisionResult(BaseModel):
    accounts: list[AgentAccountProvisionRead]
    created_count: int
    provisioned_count: int


class GpAccountProvisionRequest(BaseModel):
    agent_name: str = Field(min_length=1, max_length=255)


class GpAccountProvisionResult(BaseModel):
    account: AgentAccountProvisionRead | None = None
    created: bool = False
    provisionned: bool = False
    temporary_password: str | None = None


class GpAccountBatchProvisionRequest(BaseModel):
    agent_names: list[str] = Field(default_factory=list, min_length=1, max_length=500)


class GpAccountBatchProvisionResult(BaseModel):
    accounts: list[AgentAccountProvisionRead] = Field(default_factory=list)
    created_count: int = 0
    provisioned_count: int = 0
    skipped_count: int = 0
    skipped_agent_names: list[str] = Field(default_factory=list)


class GpMcrAuditImportRead(BaseModel):
    id: int
    batch_type: str
    period: str | None = None
    snapshot_date: date
    file_name: str
    imported_at: datetime


class GpMcrAuditNewAgentRead(BaseModel):
    agent_name: str
    normalized_key: str
    agency_names: list[str]
    loan_count: int
    has_account: bool
    user_id: int | None = None
    email: str | None = None
    account_status: str
    action: str
    reason: str | None = None
    associated_agent_id: int | None = None
    associated_agent_name: str | None = None


class GpMcrAuditMissingAccountRead(BaseModel):
    user_id: int
    agent_name: str
    email: str
    agency_name: str | None = None
    agent_id: int | None = None
    is_active: bool
    must_change_password: bool
    temporary_password_available: bool
    account_status: str


class GpMcrAuditRead(BaseModel):
    import_batch: GpMcrAuditImportRead | None = None
    current_state_valid: bool = False
    coverage_ratio: float = 0
    safety_message: str = ""
    new_gp_without_accounts: list[GpMcrAuditNewAgentRead] = Field(default_factory=list)
    existing_accounts_requiring_attention: list[GpMcrAuditNewAgentRead] = Field(default_factory=list)
    account_association_anomalies: list[GpMcrAuditNewAgentRead] = Field(default_factory=list)
    existing_accounts_not_in_mcr: list[GpMcrAuditMissingAccountRead] = Field(default_factory=list)


class GpMcrAuditMissingAccountDeleteRequest(BaseModel):
    account_ids: list[int] = Field(default_factory=list, min_length=1, max_length=500)


class GpMcrAuditMissingAccountDeleteResult(BaseModel):
    deleted_count: int = Field(default=0, ge=0)
    skipped_count: int = Field(default=0, ge=0)
    deleted_user_ids: list[int] = Field(default_factory=list)
    skipped_user_ids: list[int] = Field(default_factory=list)


class AgentMatriculeAdminRead(BaseModel):
    agent_id: int
    agent_name: str
    agency_id: int
    agency_name: str
    matricule: str | None = None
    source: str | None = None
    source_row: int | None = None
    status: str = "MISSING"
    anomaly: str | None = None
    updated_at: datetime | None = None
    updated_by_user_id: int | None = None


class AgentMatriculeAdminPage(BaseModel):
    items: list[AgentMatriculeAdminRead] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0
    agents_total: int = 0
    agents_without_matricule: int = 0
    duplicate_matricules: int = 0
    orphan_mappings: int = 0


class AgentMatriculeUpdate(BaseModel):
    matricule: str | None = Field(default=None, max_length=64)
    clear: bool = False
    expected_updated_at: datetime | None = None


class GpActiveAgentRead(BaseModel):
    agent_id: int
    agent_name: str
    agency_id: int
    agency_name: str
    matricule: str | None = None
    source: str | None = None
    user_ids: list[int] = Field(default_factory=list)
    logins: list[str] = Field(default_factory=list)
    account_statuses: list[str] = Field(default_factory=list)
    is_active: bool = True
    updated_at: datetime | None = None


class GpActiveAgentPage(BaseModel):
    items: list[GpActiveAgentRead] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class GpActiveAgentCreate(BaseModel):
    agent_name: str = Field(min_length=1, max_length=255)
    agency_id: int
    matricule: str | None = Field(default=None, max_length=64)


class GpActiveAgentUpdate(BaseModel):
    agent_name: str = Field(min_length=1, max_length=255)
    agency_id: int
    matricule: str | None = Field(default=None, max_length=64)
    expected_updated_at: datetime | None = None


class GpActiveAgentDeactivate(BaseModel):
    confirmation: str = Field(min_length=1, max_length=64)


class GpActiveAgentReactivate(BaseModel):
    confirmation: str = Field(min_length=1, max_length=64)


class AgentLifecycleImportRead(BaseModel):
    id: int
    snapshot_date: date
    file_name: str
    imported_at: datetime | None = None


class AgentLifecycleCandidateRead(BaseModel):
    agent_id: int | None = None
    agent_name: str | None = None
    agency_id: int | None = None
    agency_name: str | None = None
    matricule: str | None = None
    user_ids: list[int] = Field(default_factory=list)
    user_emails: list[str] = Field(default_factory=list)
    classification: str
    reason: str
    mcr_agencies: list[str] = Field(default_factory=list)
    mcr_loan_count: int = 0
    historical_references: dict[str, int] = Field(default_factory=dict)
    physical_deletion_blocked: bool = False


class AgentLifecycleAccountWithoutAgentRead(BaseModel):
    user_id: int
    email: str
    full_name: str
    agent_id: int | None = None
    reason: str


class AgentLifecyclePreviewRead(BaseModel):
    import_batch: AgentLifecycleImportRead | None = None
    current_state_valid: bool
    coverage_ratio: float
    safety_message: str
    mcr_agents_count: int
    active_agents_count: int
    active_mcr_with_account: list[AgentLifecycleCandidateRead] = Field(default_factory=list)
    active_mcr_without_account: list[AgentLifecycleCandidateRead] = Field(default_factory=list)
    absent_mcr_with_account: list[AgentLifecycleCandidateRead] = Field(default_factory=list)
    absent_mcr_without_account: list[AgentLifecycleCandidateRead] = Field(default_factory=list)
    accounts_without_agent: list[AgentLifecycleAccountWithoutAgentRead] = Field(default_factory=list)
    ambiguous: list[AgentLifecycleCandidateRead] = Field(default_factory=list)
    physical_deletion_blocked: list[AgentLifecycleCandidateRead] = Field(default_factory=list)


class AgentLifecycleRetireRequest(BaseModel):
    agent_ids: list[int] = Field(min_length=1, max_length=100)
    current_state_batch_id: int = Field(gt=0)
    confirmation: str = Field(min_length=1, max_length=64)


class AgentLifecycleRetireResult(BaseModel):
    retired_agent_ids: list[int] = Field(default_factory=list)
    disabled_user_ids: list[int] = Field(default_factory=list)
    current_state_batch_id: int
    historical_data_preserved: bool


class PasswordResetRequest(BaseModel):
    temporary_password: str | None = Field(default=None, min_length=12)


class PasswordResetRead(BaseModel):
    user: UserRead
    temporary_password: str | None = None
    generated_password: bool = True


class PasswordSetupRequest(BaseModel):
    token: str = Field(min_length=16)
    password: str = Field(min_length=12)


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12)
