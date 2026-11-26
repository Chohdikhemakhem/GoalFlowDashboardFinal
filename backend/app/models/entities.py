from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Column,
    CheckConstraint,
    JSON,
    Date,
    DateTime,
    Float,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Table,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import ComplaintStatus, ImportBatchType, TargetType, UserRole

class TegRules(Base):
    __tablename__ = "teg_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    nominal_rate: Mapped[float] = mapped_column(Float, default=24.0)
    fee_rate: Mapped[float] = mapped_column(Float, default=2.5)
    ins_rate: Mapped[float] = mapped_column(Float, default=0.46)
    ird: Mapped[float] = mapped_column(Float, default=10.0)
    acv_cap: Mapped[float] = mapped_column(Float, default=6000.0)
    agr_cap: Mapped[float] = mapped_column(Float, default=40000.0)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class TegRulesAudit(Base):
    __tablename__ = "teg_rules_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    modified_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )
    modified_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    previous_values_json: Mapped[dict] = mapped_column(JSON)
    new_values_json: Mapped[dict] = mapped_column(JSON)

class Agency(Base):
    __tablename__ = "agencies"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


custom_access_profile_agencies = Table(
    "custom_access_profile_agencies",
    Base.metadata,
    Column("custom_access_profile_id", ForeignKey("custom_access_profiles.id", ondelete="CASCADE"), primary_key=True),
    Column("agency_id", ForeignKey("agencies.id", ondelete="RESTRICT"), primary_key=True),
)


class CustomAccessProfile(Base):
    """A reusable agency perimeter; functional permissions remain on User.role."""

    __tablename__ = "custom_access_profiles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    agencies: Mapped[list[Agency]] = relationship(secondary=custom_access_profile_agencies)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    # Historical metrics keep their technical agent identity.  Lifecycle
    # synchronisation therefore retires an identity instead of deleting rows
    # referenced by historical facts.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    retired_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    retired_from_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    retired_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    agency: Mapped[Agency] = relationship()
    __table_args__ = (UniqueConstraint("name", "agency_id", name="uq_agent_agency"),)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    hashed_password: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), default=UserRole.PORTFOLIO_MANAGER)
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id"), nullable=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id"), nullable=True)
    custom_access_profile_id: Mapped[int | None] = mapped_column(
        ForeignKey("custom_access_profiles.id", ondelete="SET NULL"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    session_nonce: Mapped[int] = mapped_column(Integer, default=0)
    failed_login_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    temporary_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    excluded_from_gp_mcr_audit_at: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, index=True
    )
    excluded_from_gp_mcr_audit_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    agency: Mapped[Agency | None] = relationship(foreign_keys=[agency_id])
    agent: Mapped[Agent | None] = relationship(foreign_keys=[agent_id])
    custom_access_profile: Mapped[CustomAccessProfile | None] = relationship(foreign_keys=[custom_access_profile_id])


class ModuleVisibility(Base):
    """Global visibility switches, without replacing role permissions."""

    __tablename__ = "module_visibility"

    id: Mapped[int] = mapped_column(primary_key=True)
    module_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    module_name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(String(500), default="")
    is_visible: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now(), nullable=False
    )
    updated_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    updated_by_user = relationship("User", foreign_keys=[updated_by_user_id])


class GpDirectoryImport(Base):
    """Audit record for a validated GP directory workbook import."""

    __tablename__ = "gp_directory_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    imported_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="CONFIRMED")
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    gp_count: Mapped[int] = mapped_column(Integer, default=0)
    ignored_non_gp_count: Mapped[int] = mapped_column(Integer, default=0)
    new_count: Mapped[int] = mapped_column(Integer, default=0)
    matched_count: Mapped[int] = mapped_column(Integer, default=0)
    changed_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    invalid_count: Mapped[int] = mapped_column(Integer, default=0)
    ambiguous_count: Mapped[int] = mapped_column(Integer, default=0)
    missing_matricule_count: Mapped[int] = mapped_column(Integer, default=0)
    errors_json: Mapped[list] = mapped_column(JSON, default=list)


class GpDirectoryEntry(Base):
    __tablename__ = "gp_directory_entries"
    __table_args__ = (UniqueConstraint("import_id", "source_row", name="uq_gp_directory_import_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("gp_directory_imports.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_row: Mapped[int] = mapped_column(Integer, nullable=False)
    matricule: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    agency_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    manager: Mapped[str | None] = mapped_column(String(255), nullable=True)
    position: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_status: Mapped[str | None] = mapped_column(String(64), nullable=True)
    normalized_name: Mapped[str] = mapped_column(String(255), index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    matched_agent_ids: Mapped[list] = mapped_column(JSON, default=list)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    anomaly: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_data: Mapped[dict] = mapped_column(JSON, default=dict)


class GpDirectoryAgencyMapping(Base):
    """Validated alias from a source workbook agency label to an existing agency."""

    __tablename__ = "gp_directory_agency_mappings"
    __table_args__ = (UniqueConstraint("source_key", name="uq_gp_directory_agency_source_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    source_name: Mapped[str] = mapped_column(String(255), nullable=False)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), nullable=False, index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class LoginAudit(Base):
    __tablename__ = "login_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str] = mapped_column(String(255), index=True)
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), index=True)
    ip_address: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    logged_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class SupportActionAudit(Base):
    __tablename__ = "support_action_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    actor_email: Mapped[str] = mapped_column(String(255), index=True)
    actor_role: Mapped[UserRole] = mapped_column(Enum(UserRole), index=True)
    action: Mapped[str] = mapped_column(String(64), index=True)
    target_type: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    target_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    target_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    result: Mapped[str] = mapped_column(String(32), default="success", index=True)
    ip_address: Mapped[str | None] = mapped_column(String(128), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    details_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    actor_user: Mapped[User | None] = relationship(foreign_keys=[actor_user_id])


class AgentLifecycleSyncAudit(Base):
    """Immutable audit trail for explicitly confirmed agent retirements."""

    __tablename__ = "agent_lifecycle_sync_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    current_state_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(32), index=True)
    agent_ids: Mapped[list] = mapped_column(JSON, default=list)
    disabled_user_ids: Mapped[list] = mapped_column(JSON, default=list)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class ActivitySector(Base):
    __tablename__ = "activity_sectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    acm_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
    )
    versions: Mapped[list["AcmRateVersionDetail"]] = relationship(back_populates="sector")


class CategorySectorMapping(Base):
    __tablename__ = "category_sector_mappings"

    id: Mapped[int] = mapped_column(primary_key=True)
    category_desc: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    activity_sector_id: Mapped[int] = mapped_column(ForeignKey("activity_sectors.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
    )

    activity_sector: Mapped[ActivitySector] = relationship()


class AcmRateVersion(Base):
    __tablename__ = "acm_rate_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    effective_start_date: Mapped[date] = mapped_column(Date, index=True)
    effective_end_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    is_open_ended: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    status: Mapped[str] = mapped_column(String(20), default="historique", index=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)

    created_by_user: Mapped[User | None] = relationship(foreign_keys=[created_by_user_id])
    details: Mapped[list["AcmRateVersionDetail"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )
    audit_entries: Mapped[list["AcmRateVersionAudit"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )


class AcmRateVersionDetail(Base):
    __tablename__ = "acm_rate_version_details"
    __table_args__ = (
        UniqueConstraint("version_id", "activity_sector_id", name="uq_acm_rate_version_details_version_sector"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("acm_rate_versions.id"), index=True)
    activity_sector_id: Mapped[int | None] = mapped_column(ForeignKey("activity_sectors.id"), nullable=True, index=True)
    sector_name: Mapped[str] = mapped_column(String(255))
    acm_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)

    version: Mapped[AcmRateVersion] = relationship(back_populates="details")
    sector: Mapped[ActivitySector | None] = relationship(back_populates="versions")


class AcmRateVersionAudit(Base):
    __tablename__ = "acm_rate_version_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("acm_rate_versions.id"), index=True)
    modified_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    modified_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    comment: Mapped[str] = mapped_column(Text)
    previous_start_date: Mapped[date] = mapped_column(Date, index=True)
    previous_end_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    previous_is_open_ended: Mapped[bool] = mapped_column(Boolean, default=False)
    new_start_date: Mapped[date] = mapped_column(Date, index=True)
    new_end_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    new_is_open_ended: Mapped[bool] = mapped_column(Boolean, default=False)
    previous_values_json: Mapped[dict] = mapped_column(JSON)
    new_values_json: Mapped[dict] = mapped_column(JSON)

    version: Mapped[AcmRateVersion] = relationship(back_populates="audit_entries")
    modified_by_user: Mapped[User | None] = relationship(foreign_keys=[modified_by_user_id])


class TaegDailySnapshot(Base):
    __tablename__ = "taeg_daily_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id"), nullable=True, index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    period_month: Mapped[int] = mapped_column(Integer, index=True)
    period_year: Mapped[int] = mapped_column(Integer, index=True)
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id"), nullable=True, index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id"), nullable=True, index=True)
    sector_id: Mapped[int | None] = mapped_column(ForeignKey("activity_sectors.id"), nullable=True, index=True)
    sector_name: Mapped[str] = mapped_column(String(255), index=True)
    credits_count: Mapped[int] = mapped_column(Integer, default=0)
    disbursement_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    taeg_calculated: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0)
    taeg_weighted_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), default=0)
    acm_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    status: Mapped[str] = mapped_column(String(32), default="conforme")

    import_batch: Mapped["ImportBatch | None"] = relationship()
    agency: Mapped[Agency | None] = relationship(foreign_keys=[agency_id])
    agent: Mapped[Agent | None] = relationship(foreign_keys=[agent_id])
    sector: Mapped[ActivitySector | None] = relationship(foreign_keys=[sector_id])
    __table_args__ = (
        UniqueConstraint(
            "snapshot_date",
            "agency_id",
            "agent_id",
            "sector_name",
            name="uq_taeg_daily_snapshot_scope",
        ),
    )



class RestructuredContract(Base):
    __tablename__ = "restructured_contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_contract_no: Mapped[str | None] = mapped_column(String(100), nullable=True)
    contract_no: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    normalized_contract_no: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    credit_family: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    restructure_label: Mapped[str | None] = mapped_column(String(80), nullable=True)
    delay_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    in_mcr: Mapped[str | None] = mapped_column(String(40), nullable=True)
    category_desc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    loan_duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    # Presence in the last validated CURRENT_STATE MCR only.  This is not a
    # repayment or accounting closure status.
    statut: Mapped[str] = mapped_column(
        String(8),
        nullable=False,
        default="ACTIF",
        server_default="INACTIF",
        index=True,
    )
    completed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "statut IN ('ACTIF', 'INACTIF')",
            name="ck_restructured_contracts_statut",
        ),
    )


class PendingRestructuredContract(Base):
    __tablename__ = "pending_restructured_contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_no: Mapped[str] = mapped_column(String(100), nullable=False)
    normalized_contract_no: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    credit_family: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    category_desc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    agency_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    disbursement_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    disbursement_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    shift_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    loan_duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    missing_fields: Mapped[list | None] = mapped_column(JSON, nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    detected_from_import: Mapped[int | None] = mapped_column(ForeignKey("import_batches.id"), nullable=True, index=True)
    completed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    import_batch: Mapped["ImportBatch | None"] = relationship(foreign_keys=[detected_from_import])
    completed_by: Mapped[User | None] = relationship(foreign_keys=[completed_by_user_id])


class RestructuredScheduleRow(Base):
    __tablename__ = "restructured_schedule_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    agency_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_number: Mapped[str] = mapped_column(String(100), index=True)
    t24_reference_number: Mapped[str | None] = mapped_column(String(100), nullable=True)
    culoanpart_reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    issue_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    installment_no: Mapped[int] = mapped_column(Integer)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    total_installment: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    principal_paid: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    interest_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    interest_paid: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    principal_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    outstanding_after_payment: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 3), nullable=True
    )
    total_penalty_amt: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    penalty_interest_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 3), nullable=True
    )
    unpaid_interest: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    unpaid_penalty_interest: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 3), nullable=True
    )
    all_paid: Mapped[bool] = mapped_column(Boolean, default=False)
    value_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    receipt_no: Mapped[str | None] = mapped_column(String(100), nullable=True)
    transaction_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    schedule_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    delay_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "account_number",
            "installment_no",
            name="uq_restructured_schedule_account_installment",
        ),
    )


class RestructuredScheduleRowHistory(Base):
    """Immutable previous versions of changed Schedule instalments."""

    __tablename__ = "restructured_schedule_row_history"
    __table_args__ = (
        UniqueConstraint(
            "source_import_log_id", "account_number", "installment_no",
            name="uq_schedule_history_import_account_installment",
        ),
        Index("ix_schedule_history_account_installment", "account_number", "installment_no"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source_import_log_id: Mapped[int | None] = mapped_column(
        ForeignKey("restructured_import_logs.id", ondelete="SET NULL"), nullable=True, index=True,
    )
    account_number: Mapped[str] = mapped_column(String(100), index=True)
    installment_no: Mapped[int] = mapped_column(Integer)
    row_data: Mapped[dict] = mapped_column(JSON)
    archived_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class RestructuredAnalysisResult(Base):
    __tablename__ = "restructured_analysis_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_no: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    agency_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    delay_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 3), nullable=True)
    loan_duration: Mapped[int | None] = mapped_column(Integer, nullable=True)
    schedule_status: Mapped[str | None] = mapped_column(String(120), nullable=True)
    consecutive_paid_count: Mapped[int] = mapped_column(Integer, default=0)
    max_series_installments: Mapped[str | None] = mapped_column(Text, nullable=True)
    max_series_dates: Mapped[str | None] = mapped_column(Text, nullable=True)
    paid_installments_after_delay: Mapped[int] = mapped_column(Integer, default=0)
    anomaly_detected: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    anomaly_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    paid_last_four_status: Mapped[str] = mapped_column(String(10), default="N/A", index=True)
    last_paid_installment_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_paid_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    closure_status: Mapped[str] = mapped_column(String(40), default="N/A", index=True)
    last_calculated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class RestructuredGapResult(Base):
    __tablename__ = "restructured_gap_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_no: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    agency_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    agent_name: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    due_date_1: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date_2: Mapped[date | None] = mapped_column(Date, nullable=True)
    installment_no_1: Mapped[int | None] = mapped_column(Integer, nullable=True)
    installment_no_2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gap_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_gap_count: Mapped[int] = mapped_column(Integer, default=0)
    last_calculated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class RestructuredImportLog(Base):
    __tablename__ = "restructured_import_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_type: Mapped[str] = mapped_column(String(30), index=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_seconds: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    row_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    inserted_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    deleted_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recalculated_contracts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    progress_percent: Mapped[int | None] = mapped_column(Integer, nullable=True)
    phase: Mapped[str | None] = mapped_column(String(40), nullable=True)
    source_rows_seen: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ignored_rows_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rows_per_second: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    eta_seconds: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    memory_peak_mb: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    last_activity_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    phase_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str | None] = mapped_column(String(20), nullable=True, index=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    jti: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    replaced_by_id: Mapped[int | None] = mapped_column(ForeignKey("refresh_tokens.id"), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class PasswordSetupToken(Base):
    __tablename__ = "password_setup_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    is_reset: Mapped[bool] = mapped_column(Boolean, default=False)
    issued_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    user: Mapped[User] = relationship(foreign_keys=[user_id])


class LoanRaw(Base):
    __tablename__ = "loans_raw"

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_id: Mapped[str] = mapped_column(String(100), index=True)
    client_ncni: Mapped[str | None] = mapped_column(String(120), nullable=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    client_rating: Mapped[str | None] = mapped_column(String(100), nullable=True)
    category_desc: Mapped[str | None] = mapped_column(String(255), nullable=True)
    teg_rate: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    disbursement_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    principal_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    principal_due: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    interest_due_amt: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total_scheduled_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    total_scheduled_amount_provided: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    pd_indicator: Mapped[str | None] = mapped_column(String(100), nullable=True)
    pd_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_repayment_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    restructuration_indicator: Mapped[str | None] = mapped_column(String(100), nullable=True)
    max_overdue_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_overdue_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    loan_credit_risk: Mapped[str | None] = mapped_column(String(100), nullable=True)
    days_overdue: Mapped[int] = mapped_column(Integer, default=0)
    total_due: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    status: Mapped[str] = mapped_column(String(100), default="active")
    disbursement_date: Mapped[date] = mapped_column(Date)
    maturity_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    next_schedule_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id"), nullable=True, index=True
    )
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    import_batch: Mapped[ImportBatch | None] = relationship(back_populates="loans")
    __table_args__ = (
        UniqueConstraint("contract_no", "snapshot_date", name="uq_loan_snapshot"),
    )


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_type: Mapped[ImportBatchType] = mapped_column(
        Enum(ImportBatchType), index=True
    )
    period: Mapped[str | None] = mapped_column(String(7), nullable=True, index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    loans: Mapped[list[LoanRaw]] = relationship(back_populates="import_batch")
    __table_args__ = (
        UniqueConstraint(
            "batch_type", "period", name="uq_import_batch_type_period"
        ),
    )


class SavingImportBatch(Base):
    """Immutable, validated MCR_SAVING snapshot metadata.

    This deliberately does not reuse ``import_batches``: savings accounts are
    not credit contracts and must never enter the GLP/PAR import lifecycle.
    """

    __tablename__ = "saving_import_batches"

    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="VALID")
    total_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recognized_client_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    recognized_account_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unmatched_client_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ambiguous_assignment_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consolidated_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    errors_json: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    imported_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    imported_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    rows: Mapped[list["SavingAccountSnapshot"]] = relationship(
        back_populates="import_batch", cascade="all, delete-orphan"
    )
    issues: Mapped[list["SavingImportIssue"]] = relationship(
        back_populates="import_batch", cascade="all, delete-orphan"
    )
    imported_by = relationship("User", foreign_keys=[imported_by_user_id])


class SavingAccountSnapshot(Base):
    """One internal account as reported by one MCR_SAVING snapshot."""

    __tablename__ = "saving_account_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int] = mapped_column(
        ForeignKey("saving_import_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )


    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    account_number: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    bound_account: Mapped[str | None] = mapped_column(String(150), nullable=True)
    client_number: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    client_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    client_first_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    gender: Mapped[str | None] = mapped_column(String(32), nullable=True)
    client_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sector: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dao: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dao_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dao_description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parent_dao: Mapped[str | None] = mapped_column(String(255), nullable=True)
    parent_dao_description: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_user: Mapped[str | None] = mapped_column(String(255), nullable=True)
    dept_level: Mapped[str | None] = mapped_column(String(255), nullable=True)
    delivery_point: Mapped[str | None] = mapped_column(String(255), nullable=True)
    account_creation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_movement_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_movement_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    term_deposit_maturity_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Keep the source value for auditability.  ``outstanding_principal`` is
    # the operational/display balance, whose sign follows the MCR_SAVING
    # convention requested by the business (- source outstanding principal).
    source_outstanding_principal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    outstanding_principal: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    average_outstanding_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    cumulative_debit_mvt: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    cumulative_credit_mvt: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    cumulative_mvt: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    interests_accrued: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    term_deposit_status: Mapped[str | None] = mapped_column(String(100), nullable=True)
    total_interest_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    customer_dao: Mapped[str | None] = mapped_column(String(255), nullable=True)
    saving_rate: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(32), nullable=True)
    sp_maturity_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id", ondelete="SET NULL"), nullable=True, index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    match_status: Mapped[str] = mapped_column(String(32), nullable=False, default="CLIENT_UNMATCHED", index=True)
    match_detail: Mapped[str | None] = mapped_column(String(500), nullable=True)

    import_batch: Mapped[SavingImportBatch] = relationship(back_populates="rows")
    agency: Mapped[Agency | None] = relationship(foreign_keys=[agency_id])
    agent: Mapped[Agent | None] = relationship(foreign_keys=[agent_id])
    __table_args__ = (
        UniqueConstraint("import_batch_id", "account_number", name="uq_saving_snapshot_account"),
        Index("ix_saving_snapshot_batch_client", "import_batch_id", "client_number"),
    )


class SavingImportIssue(Base):
    """Auditable validation and consolidation detail for a saving import."""

    __tablename__ = "saving_import_issues"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_batch_id: Mapped[int] = mapped_column(
        ForeignKey("saving_import_batches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_row_number: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    issue_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    column_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    raw_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    converted_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)

    import_batch: Mapped[SavingImportBatch] = relationship(back_populates="issues")


class DailyMetric(Base):
    __tablename__ = "daily_metrics"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    disbursement_count: Mapped[int] = mapped_column(Integer, default=0)
    disbursement_volume: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    nb_clients: Mapped[int] = mapped_column(Integer, default=0)
    outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    healthy_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_0: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_1_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_1_15: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_16_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_31_60: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_61_90: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_91_120: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_120: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    par_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    agency: Mapped[Agency] = relationship()
    agent: Mapped[Agent] = relationship()
    __table_args__ = (UniqueConstraint("agency_id", "agent_id", "date", name="uq_daily_metric"),)


class Target(Base):
    __tablename__ = "targets"

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[TargetType] = mapped_column(
        Enum(TargetType, native_enum=False, length=16),
        default=TargetType.AGENCY,
        index=True,
    )
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id"), nullable=True, index=True)
    month: Mapped[int] = mapped_column(Integer)
    year: Mapped[int] = mapped_column(Integer)
    active_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    active_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_disbursement_count: Mapped[int] = mapped_column(Integer, default=0)
    target_nb_clients: Mapped[int] = mapped_column(Integer, default=0)
    target_disbursement: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_par: Mapped[Decimal] = mapped_column(Numeric(8, 4), default=0)
    target_healthy_outstanding: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_par_0: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_par_1_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_par_31_60: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_par_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, onupdate=func.now())
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True, default=None)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True, default=None)

    agency: Mapped[Agency] = relationship()
    agent: Mapped[Agent | None] = relationship()
    created_by_user: Mapped["User | None"] = relationship(foreign_keys=[created_by])
    updated_by_user: Mapped["User | None"] = relationship(foreign_keys=[updated_by])
    __table_args__ = (
        UniqueConstraint("target_type", "agent_id", "month", "year", name="uq_target_agent_scope"),
    )


class ParReductionTarget(Base):
    __tablename__ = "par_reduction_targets"

    id: Mapped[int] = mapped_column(primary_key=True)
    agency_id: Mapped[int] = mapped_column(ForeignKey("agencies.id"), index=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id"), index=True)
    month: Mapped[int] = mapped_column(Integer, index=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    target_par30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_cohort_1_15: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    target_cohort_16_30: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    agency: Mapped[Agency] = relationship()
    agent: Mapped[Agent] = relationship()
    __table_args__ = (
        UniqueConstraint("agent_id", "month", "year", name="uq_par_reduction_target_agent_period"),
    )


class BonusRule(Base):
    __tablename__ = "bonus_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    formula: Mapped[dict] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class BonusResult(Base):
    __tablename__ = "bonus_results"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    bonus_rule_id: Mapped[int] = mapped_column(ForeignKey("bonus_rules.id"))
    month: Mapped[int] = mapped_column(Integer)
    year: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    calculated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    user: Mapped[User] = relationship()
    rule: Mapped[BonusRule] = relationship()
    __table_args__ = (UniqueConstraint("user_id", "bonus_rule_id", "month", "year", name="uq_bonus_result"),)


class Complaint(Base):
    __tablename__ = "complaints"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    subject: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[ComplaintStatus] = mapped_column(
        Enum(ComplaintStatus), default=ComplaintStatus.OPEN
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    user: Mapped[User] = relationship()
