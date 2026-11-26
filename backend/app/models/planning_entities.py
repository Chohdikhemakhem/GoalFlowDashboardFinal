from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PlanningRuleConfig(Base):
    __tablename__ = "planning_rule_configs"
    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    config: Mapped[dict] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlanningRuleAudit(Base):
    """Append-only audit record for each SUPER_ADMIN rule change."""

    __tablename__ = "planning_rule_audits"
    id: Mapped[int] = mapped_column(primary_key=True)
    rule_config_id: Mapped[int | None] = mapped_column(
        ForeignKey("planning_rule_configs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    operation: Mapped[str] = mapped_column(String(16), index=True)
    previous_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_config: Mapped[dict] = mapped_column(JSON)
    changed_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlanningGenerationRun(Base):
    __tablename__ = "planning_generation_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trigger: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(16), index=True)
    items_count: Mapped[int] = mapped_column(Integer, default=0)
    priority_counts: Mapped[dict] = mapped_column(JSON, default=dict)
    previous_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    previous_gap_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    warnings: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    rules_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    triggered_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PlanningItem(Base):
    __tablename__ = "planning_items"
    __table_args__ = (UniqueConstraint("snapshot_date", "contract_no", name="uq_planning_date_contract"), Index("ix_planning_agent_date", "agent_name", "snapshot_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    client_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    client_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    region: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    dpd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    glp: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    total_scheduled: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    par_level: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    dpd_evolution: Mapped[int | None] = mapped_column(Integer, nullable=True)
    glp_evolution: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    previous_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    signals: Mapped[list] = mapped_column(JSON, default=list)
    risk_score: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, server_default="0")
    final_score: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, server_default="0", index=True)
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    priority: Mapped[str] = mapped_column(String(2), index=True)
    risk_reasons: Mapped[list] = mapped_column(JSON, default=list)
    recommended_action: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="TODO", index=True)
    is_planning_eligible: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", index=True)
    planning_exclusion_reason: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    action_bonus: Mapped[Decimal] = mapped_column(Numeric(8, 2), default=0, server_default="0")
    rules_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    generation_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True, index=True
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    source_data: Mapped[dict] = mapped_column(JSON, default=dict)


class PlanningAction(Base):
    __tablename__ = "planning_actions"
    __table_args__ = (
        Index("ix_planning_action_agent_date", "agent_name", "action_date"),
        Index("ix_planning_action_idempotency", "idempotency_key", unique=True),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    planning_item_id: Mapped[int | None] = mapped_column(ForeignKey("planning_items.id", ondelete="SET NULL"), nullable=True, index=True)
    contract_no: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    action_date: Mapped[date] = mapped_column(Date, index=True)
    action_type: Mapped[str] = mapped_column(String(40), index=True)
    result: Mapped[str | None] = mapped_column(String(80), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    promise_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    promise_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    promise_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    next_action: Mapped[str | None] = mapped_column(String(255), nullable=True)
    next_action_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    week_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    week_item_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    client_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_by_user_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    travel_address: Mapped[str | None] = mapped_column(String(512), nullable=True)
    governorate_code: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    delegation_code: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    client_phone: Mapped[str | None] = mapped_column(String(8), nullable=True)
    visit_reason: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    visit_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    prospect_activity: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prospection_object: Mapped[str | None] = mapped_column(String(255), nullable=True)
    prospection_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE", index=True)


class PlanningVisitExpectation(Base):
    """Expected credit visits persisted independently from realised actions."""

    __tablename__ = "planning_visit_expectations"
    __table_args__ = (
        UniqueConstraint("contract_no", "visit_type", "due_date", name="uq_planning_visit_expectation"),
        Index("ix_planning_visit_expectation_scope_due", "agent_name", "agency_name", "due_date"),
        Index("ix_planning_visit_expectation_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    planning_item_id: Mapped[int | None] = mapped_column(ForeignKey("planning_items.id", ondelete="SET NULL"), nullable=True, index=True)
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    client_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    client_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    region: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    visit_type: Mapped[str] = mapped_column(String(32), index=True)
    source_disbursement_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    reference_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), default="TO_PLAN", server_default="TO_PLAN", index=True)
    scheduled_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    planning_week_item_id: Mapped[int | None] = mapped_column(ForeignKey("planning_week_items.id", ondelete="SET NULL"), nullable=True, index=True)
    planning_action_id: Mapped[int | None] = mapped_column(ForeignKey("planning_actions.id", ondelete="SET NULL"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class AgentMatricule(Base):
    __tablename__ = "agent_matricules"
    __table_args__ = (
        UniqueConstraint("agent_id", name="uq_agent_matricule_agent"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    external_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    agent_name: Mapped[str] = mapped_column(String(255))
    normalized_name: Mapped[str] = mapped_column(String(255), index=True)
    matricule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", server_default="PENDING", index=True)
    source_sheet: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    anomaly: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class MissionOrder(Base):
    __tablename__ = "mission_orders"
    __table_args__ = (
        Index("ix_mission_orders_agent_week", "agent_id", "week_start"),
        Index("ix_mission_orders_agency_status", "agency_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), nullable=True, index=True)
    agency_id: Mapped[int | None] = mapped_column(ForeignKey("agencies.id", ondelete="SET NULL"), nullable=True, index=True)
    gp_name: Mapped[str] = mapped_column(String(255))
    normalized_gp_name: Mapped[str] = mapped_column(String(255), index=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    week_start: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), default="DRAFT", server_default="DRAFT", index=True)
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    generated_file_path: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    generated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    template_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    validated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MissionOrderLine(Base):
    __tablename__ = "mission_order_lines"
    __table_args__ = (
        UniqueConstraint("planning_action_id", name="uq_mission_order_line_action"),
        Index("ix_mission_order_lines_order_date", "mission_order_id", "travel_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_order_id: Mapped[int] = mapped_column(ForeignKey("mission_orders.id", ondelete="CASCADE"), index=True)
    planning_action_id: Mapped[int] = mapped_column(ForeignKey("planning_actions.id", ondelete="RESTRICT"), index=True)
    travel_date: Mapped[date] = mapped_column(Date, index=True)
    client_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    travel_address: Mapped[str] = mapped_column(String(512))
    governorate_code: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    delegation_code: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    client_phone: Mapped[str | None] = mapped_column(String(8), nullable=True)
    visit_reason: Mapped[str] = mapped_column(String(512))
    action_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    visit_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    validation_status: Mapped[str] = mapped_column(String(16), default="PENDING", server_default="PENDING", index=True)
    validated_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    validated_by_role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    validated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    validation_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", server_default="ACTIVE", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class MissionOrderLineAudit(Base):
    """Append-only history for mission edits and individual decisions."""

    __tablename__ = "mission_order_line_audits"
    __table_args__ = (
        Index("ix_mission_line_audits_line_date", "mission_order_line_id", "created_at"),
        Index("ix_mission_line_audits_order_date", "mission_order_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    mission_order_id: Mapped[int] = mapped_column(ForeignKey("mission_orders.id", ondelete="CASCADE"), index=True)
    mission_order_line_id: Mapped[int] = mapped_column(ForeignKey("mission_order_lines.id", ondelete="CASCADE"), index=True)
    event_type: Mapped[str] = mapped_column(String(24), index=True)
    field_name: Mapped[str] = mapped_column(String(64))
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_name: Mapped[str] = mapped_column(String(255))
    actor_role: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class ReferenceGovernorate(Base):
    __tablename__ = "reference_governorates"

    code: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(100), unique=True)
    source_version: Mapped[str] = mapped_column(String(100))


class ReferenceDelegation(Base):
    __tablename__ = "reference_delegations"
    __table_args__ = (
        UniqueConstraint("governorate_code", "label", name="uq_reference_delegation_governorate_label"),
        Index("ix_reference_delegations_governorate", "governorate_code"),
    )

    code: Mapped[int] = mapped_column(Integer, primary_key=True)
    governorate_code: Mapped[int] = mapped_column(ForeignKey("reference_governorates.code"), nullable=False)
    label: Mapped[str] = mapped_column(String(100), nullable=False)
    source_version: Mapped[str] = mapped_column(String(100), nullable=False)


class PlanningWeek(Base):
    __tablename__ = "planning_weeks"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_start: Mapped[date] = mapped_column(Date, unique=True, index=True)
    week_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", index=True)
    baseline_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    baseline_requested_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    baseline_is_exact: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    baseline_import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True
    )
    rules_version_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_trigger: Mapped[str] = mapped_column(String(16), default="IMPORT")
    created_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    final_stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class PlanningWeekItem(Base):
    __tablename__ = "planning_week_items"
    __table_args__ = (
        UniqueConstraint("week_id", "contract_no", name="uq_planning_week_contract"),
        Index("ix_planning_week_items_week_selection", "week_id", "selected_for_week_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[int] = mapped_column(Integer, index=True)
    planning_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("planning_items.id", ondelete="SET NULL"), nullable=True, index=True
    )
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    client_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    client_name: Mapped[str | None] = mapped_column(String(512), nullable=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    region: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    start_dpd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    start_glp: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    start_total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    start_par_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_dpd: Mapped[int | None] = mapped_column(Integer, nullable=True)
    current_glp: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    current_total_due: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    current_par_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    current_snapshot_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dpd_change_since_monday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    glp_change_since_monday: Mapped[Decimal | None] = mapped_column(Numeric(18, 2), nullable=True)
    par_level_changed_since_baseline: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    absent_from_latest_mcr: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    signals: Mapped[list] = mapped_column(JSON, default=list)
    priority_planned: Mapped[str] = mapped_column(String(2), index=True)
    final_score_planned: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    score_breakdown: Mapped[dict] = mapped_column(JSON, default=dict)
    risk_reasons: Mapped[list] = mapped_column(JSON, default=list)
    recommended_action: Mapped[str] = mapped_column(String(255))
    priority_current: Mapped[str | None] = mapped_column(String(2), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="TODO", index=True)
    regularized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    selected_for_week_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    selected_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    scheduled_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    legacy_calendar_migrated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    visit_expectation_id: Mapped[int | None] = mapped_column(ForeignKey("planning_visit_expectations.id", ondelete="SET NULL"), nullable=True, index=True)
    expected_visit_type: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    expected_visit_due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    expected_visit_deadline_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_visit_disbursement_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    expected_visit_status: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)


class PlanningScheduleEvent(Base):
    __tablename__ = "planning_schedule_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_item_id: Mapped[int] = mapped_column(Integer, index=True)
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    event_type: Mapped[str] = mapped_column(String(16), index=True)
    from_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    to_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PlanningCalendarEntry(Base):
    __tablename__ = "planning_calendar_entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[int] = mapped_column(Integer, index=True)
    week_item_id: Mapped[int] = mapped_column(Integer, index=True)
    contract_no: Mapped[str] = mapped_column(String(100), index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    region: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    scheduled_date: Mapped[date] = mapped_column(Date, index=True)
    time_slot: Mapped[str | None] = mapped_column(String(32), nullable=True)
    planned_action_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="PLANNED", index=True)
    linked_action_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_by_user_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class PlanningAlert(Base):
    __tablename__ = "planning_alerts"
    __table_args__ = (UniqueConstraint("week_id", "agent_name", "alert_type", name="uq_planning_week_agent_alert"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    week_id: Mapped[int] = mapped_column(Integer, index=True)
    agent_name: Mapped[str] = mapped_column(String(255), index=True)
    agency_name: Mapped[str] = mapped_column(String(255), index=True)
    region: Mapped[str | None] = mapped_column(String(16), nullable=True)
    alert_type: Mapped[str] = mapped_column(String(32))
    threshold: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    completion_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    planned_count: Mapped[int] = mapped_column(Integer)
    done_count: Mapped[int] = mapped_column(Integer)
    remaining_count: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_status: Mapped[str] = mapped_column(String(20), default="NOT_CONFIGURED")
    email_attempts: Mapped[int] = mapped_column(Integer, default=0)
    email_last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    email_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlanningAlertSettings(Base):
    __tablename__ = "planning_alert_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    config: Mapped[dict] = mapped_column(JSON)
    updated_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
