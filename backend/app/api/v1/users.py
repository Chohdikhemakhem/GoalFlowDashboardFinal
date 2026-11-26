import json
import logging
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy import delete, func, select
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user, pagination, require_module_visible, require_roles
from app.db.session import get_db
from app.models.entities import (
    Agency,
    Agent,
    BonusResult,
    Complaint,
    CustomAccessProfile,
    PasswordSetupToken,
    RefreshToken,
    User,
)
from app.models.enums import UserRole
from app.schemas.auth import (
    AgentAccountProvisionRead,
    AgentAccountProvisionResult,
    AgentMatriculeAdminPage,
    AgentMatriculeAdminRead,
    AgentMatriculeUpdate,
    AgentLifecyclePreviewRead,
    AgentLifecycleRetireRequest,
    AgentLifecycleRetireResult,
    CustomAccessProfileCreate,
    CustomAccessProfileRead,
    CustomAccessProfileUpdate,
    GpActiveAgentCreate,
    GpActiveAgentDeactivate,
    GpActiveAgentReactivate,
    GpActiveAgentPage,
    GpActiveAgentRead,
    GpActiveAgentUpdate,
    GpAccountBatchProvisionRequest,
    GpAccountBatchProvisionResult,
    GpAccountProvisionRequest,
    GpAccountProvisionResult,
    GpMcrAuditMissingAccountDeleteRequest,
    GpMcrAuditMissingAccountDeleteResult,
    GpMcrAuditRead,
    PasswordResetRead,
    PasswordResetRequest,
    UserAdminRead,
    UserCreate,
    UserProvisionRead,
    UserRead,
    UserStatusUpdate,
    UserUpdate,
)
from app.schemas.common import Page
from app.schemas.common import Message
from app.schemas.gp_directory import GpDirectoryPreviewRead, GpDirectoryImportResult
from app.schemas.domain import LoginAuditDashboardRead
from app.services.agent_identity import normalized_agent_name_expression, normalized_agent_name_key
from app.services.auth_security import revoke_all_refresh_tokens
from app.services.agent_matricules import MatriculeError, list_agent_matricules, update_agent_matricule
from app.services.agent_lifecycle import AgentLifecycleError, build_agent_lifecycle_preview, retire_confirmed_agents
from app.services.gp_account_audit import build_gp_mcr_account_audit, delete_gp_accounts_from_mcr_audit
from app.services.login_audit import build_login_audit_dashboard
from app.services.support_audit import record_support_action
from app.services.user_accounts import _set_temporary_password, batch_provision_gp_accounts, ensure_agent_accounts, provision_single_gp_account
from app.services.gp_directory import MAX_GP_DIRECTORY_BYTES, build_gp_directory_preview, confirm_gp_directory_import
from app.services.gp_active_agents import GpActiveAgentError, create_active_gp, deactivate_active_gp, list_active_gp_agents, list_all_active_gp_agents, reactivate_gp, update_active_gp
from app.api.v1.reports import _styled_excel_buffer, _styled_pdf_buffer

router = APIRouter(
    prefix="/users",
    tags=["users"],
    dependencies=[Depends(require_module_visible("users"))],
)
logger = logging.getLogger(__name__)


def _validate_role_assignment(
    db: Session,
    role: UserRole,
    agency_id: int | None,
    agent_id: int | None,
) -> None:
    if role in {UserRole.SUPER_ADMIN, UserRole.ADMIN, UserRole.SUPPORT, UserRole.COMMITTEE_MEMBER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD}:
        if agency_id is not None or agent_id is not None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "invalid_role_scope",
                    "message": "agency_id and agent_id must be null for admin roles",
                },
            )
        return

    if role == UserRole.AGENCY_MANAGER:
        if agency_id is None:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_role_scope", "message": "agency_id is required for agency manager"},
            )
        return

    if role == UserRole.PORTFOLIO_MANAGER:
        if agency_id is None or agent_id is None:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "invalid_role_scope",
                    "message": "agency_id and agent_id are required for portfolio manager",
                },
            )
        agent = db.get(Agent, agent_id)
        if not agent:
            raise HTTPException(
                status_code=400,
                detail={"code": "invalid_agent", "message": "Selected agent does not exist"},
            )
        if agent.agency_id != agency_id:
            raise HTTPException(
                status_code=400,
                detail={"code": "agent_agency_mismatch", "message": "Agent does not belong to selected agency"},
            )
        return

    raise HTTPException(
        status_code=400,
        detail={"code": "invalid_role_scope", "message": "Unsupported role"},
    )


def _resolve_custom_access_profile(
    db: Session,
    profile_id: int | None,
    *,
    role: UserRole,
    actor: User,
) -> CustomAccessProfile | None:
    if profile_id is None:
        return None
    if actor.role != UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail={"code": "custom_profile_forbidden", "message": "Seul le Super Admin peut attribuer un profil personnalise."})
    if role == UserRole.SUPER_ADMIN:
        raise HTTPException(status_code=400, detail={"code": "invalid_custom_profile_role", "message": "Un Super Admin ne peut pas etre limite par un profil personnalise."})
    profile = db.scalar(
        select(CustomAccessProfile)
        .options(selectinload(CustomAccessProfile.agencies))
        .where(CustomAccessProfile.id == profile_id, CustomAccessProfile.is_active.is_(True))
    )
    if profile is None or not profile.agencies:
        raise HTTPException(status_code=400, detail={"code": "invalid_custom_profile", "message": "Le profil personnalise est introuvable ou inactif."})
    return profile


def _serialize_custom_access_profile(db: Session, profile: CustomAccessProfile) -> CustomAccessProfileRead:
    agencies = sorted(profile.agencies, key=lambda agency: agency.name)
    return CustomAccessProfileRead(
        id=profile.id,
        name=profile.name,
        is_active=profile.is_active,
        agency_ids=[agency.id for agency in agencies],
        agency_names=[agency.name for agency in agencies],
        user_count=db.scalar(select(func.count(User.id)).where(User.custom_access_profile_id == profile.id)) or 0,
    )


def _ensure_unique_portfolio_account(
    db: Session,
    agent_id: int | None,
    *,
    exclude_user_id: int | None = None,
) -> None:
    if agent_id is None:
        return
    agent = db.get(Agent, agent_id)
    if not agent:
        return
    identity_key = normalized_agent_name_key(agent.name)
    duplicate_query = (
        select(User)
        .join(Agent, User.agent_id == Agent.id)
        .where(
            User.role == UserRole.PORTFOLIO_MANAGER,
            Agent.agency_id == agent.agency_id,
            normalized_agent_name_expression(Agent.name) == identity_key,
        )
    )
    if exclude_user_id is not None:
        duplicate_query = duplicate_query.where(User.id != exclude_user_id)
    if db.scalar(duplicate_query.limit(1)):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "duplicate_portfolio_manager",
                "message": "Un compte Portfolio Manager existe deja pour ce GP.",
            },
        )


def _assert_support_user_target_allowed(actor: User, target: User) -> None:
    if actor.role != UserRole.SUPPORT:
        return
    if actor.id == target.id:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_action_forbidden", "message": "Cette action n'est pas autorisee sur votre propre compte."},
        )
    if target.role == UserRole.SUPER_ADMIN:
        raise HTTPException(
            status_code=403,
            detail={"code": "super_admin_protected", "message": "Le profil Support ne peut pas gerer un Super Admin."},
        )


def _assert_support_role_assignment_allowed(actor: User, role: UserRole) -> None:
    if actor.role != UserRole.SUPPORT:
        return
    if role in {UserRole.SUPER_ADMIN, UserRole.COMMITTEE_MEMBER, UserRole.REGIONAL_MANAGER_NORD, UserRole.REGIONAL_MANAGER_SUD}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "protected_role_assignment",
                "message": "Le profil Support ne peut pas attribuer ce role.",
            },
        )


def _ensure_last_super_admin_role_preserved(db: Session, target: User, next_role: UserRole) -> None:
    if target.role != UserRole.SUPER_ADMIN or next_role == UserRole.SUPER_ADMIN:
        return
    remaining_super_admins = db.scalar(
        select(func.count(User.id)).where(
            User.role == UserRole.SUPER_ADMIN,
            User.id != target.id,
        )
    ) or 0
    if remaining_super_admins == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "last_super_admin_protected",
                "message": "Le dernier Super Admin du systeme ne peut pas perdre ce role.",
            },
        )


def _ensure_last_active_super_admin_preserved(db: Session, target: User, next_is_active: bool) -> None:
    if target.role != UserRole.SUPER_ADMIN or next_is_active or not target.is_active:
        return
    remaining_active_super_admins = db.scalar(
        select(func.count(User.id)).where(
            User.role == UserRole.SUPER_ADMIN,
            User.is_active.is_(True),
            User.id != target.id,
        )
    ) or 0
    if remaining_active_super_admins == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "last_active_super_admin_protected",
                "message": "Le dernier Super Admin actif du systeme ne peut pas etre desactive.",
            },
        )


def _ensure_last_super_admin_not_deleted(db: Session, target: User) -> None:
    if target.role != UserRole.SUPER_ADMIN:
        return
    remaining_super_admins = db.scalar(
        select(func.count(User.id)).where(
            User.role == UserRole.SUPER_ADMIN,
            User.id != target.id,
        )
    ) or 0
    if remaining_super_admins == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "last_super_admin_protected",
                "message": "Le dernier Super Admin du systeme ne peut pas etre supprime.",
            },
        )


def _serialize_user_for_admin_view(actor: User, item: User) -> UserAdminRead:
    payload = UserAdminRead.model_validate(item)
    if actor.role == UserRole.SUPPORT:
        payload.temporary_password = None
    return payload


@router.get(
    "",
    response_model=Page[UserAdminRead],
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def list_users(
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    limit, offset = page
    items = db.scalars(
        select(User).order_by(User.is_active.desc(), User.id.desc()).limit(limit).offset(offset)
    ).all()
    return Page(
        items=[_serialize_user_for_admin_view(actor, item) for item in items],
        total=db.scalar(select(func.count(User.id))) or 0,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/access-profiles",
    response_model=list[CustomAccessProfileRead],
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def list_custom_access_profiles(db: Session = Depends(get_db)):
    profiles = db.scalars(
        select(CustomAccessProfile)
        .options(selectinload(CustomAccessProfile.agencies))
        .order_by(CustomAccessProfile.is_active.desc(), CustomAccessProfile.name.asc())
    ).all()
    return [_serialize_custom_access_profile(db, profile) for profile in profiles]


@router.post(
    "/access-profiles",
    response_model=CustomAccessProfileRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def create_custom_access_profile(
    payload: CustomAccessProfileCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    name = payload.name.strip()
    if db.scalar(select(CustomAccessProfile.id).where(func.lower(CustomAccessProfile.name) == name.lower())):
        raise HTTPException(status_code=409, detail={"code": "duplicate_custom_profile", "message": "Ce nom de profil existe deja."})
    agencies = db.scalars(select(Agency).where(Agency.id.in_(set(payload.agency_ids))).order_by(Agency.name)).all()
    if len(agencies) != len(set(payload.agency_ids)):
        raise HTTPException(status_code=400, detail={"code": "invalid_profile_agencies", "message": "Une ou plusieurs agences sont introuvables."})
    profile = CustomAccessProfile(name=name, agencies=agencies, created_by_user_id=actor.id)
    db.add(profile)
    db.commit()
    db.refresh(profile)
    return _serialize_custom_access_profile(db, profile)


@router.put(
    "/access-profiles/{profile_id}",
    response_model=CustomAccessProfileRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def update_custom_access_profile(profile_id: int, payload: CustomAccessProfileUpdate, db: Session = Depends(get_db)):
    profile = db.scalar(select(CustomAccessProfile).options(selectinload(CustomAccessProfile.agencies)).where(CustomAccessProfile.id == profile_id))
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "custom_profile_not_found", "message": "Profil personnalise introuvable."})
    name = payload.name.strip()
    if db.scalar(select(CustomAccessProfile.id).where(func.lower(CustomAccessProfile.name) == name.lower(), CustomAccessProfile.id != profile_id)):
        raise HTTPException(status_code=409, detail={"code": "duplicate_custom_profile", "message": "Ce nom de profil existe deja."})
    agencies = db.scalars(select(Agency).where(Agency.id.in_(set(payload.agency_ids))).order_by(Agency.name)).all()
    if len(agencies) != len(set(payload.agency_ids)):
        raise HTTPException(status_code=400, detail={"code": "invalid_profile_agencies", "message": "Une ou plusieurs agences sont introuvables."})
    profile.name = name
    profile.agencies = agencies
    if payload.is_active is not None:
        profile.is_active = payload.is_active
    db.commit()
    db.refresh(profile)
    return _serialize_custom_access_profile(db, profile)


@router.delete(
    "/access-profiles/{profile_id}",
    response_model=CustomAccessProfileRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def delete_or_deactivate_custom_access_profile(profile_id: int, db: Session = Depends(get_db)):
    profile = db.scalar(select(CustomAccessProfile).options(selectinload(CustomAccessProfile.agencies)).where(CustomAccessProfile.id == profile_id))
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "custom_profile_not_found", "message": "Profil personnalise introuvable."})
    assigned_count = db.scalar(select(func.count(User.id)).where(User.custom_access_profile_id == profile_id)) or 0
    if assigned_count:
        profile.is_active = False
        db.commit()
        db.refresh(profile)
        return _serialize_custom_access_profile(db, profile)
    result = _serialize_custom_access_profile(db, profile)
    db.delete(profile)
    db.commit()
    return result


@router.get(
    "/gp-mcr-audit",
    response_model=GpMcrAuditRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def get_gp_mcr_audit(db: Session = Depends(get_db)):
    return build_gp_mcr_account_audit(db)


async def _read_gp_directory_file(file: UploadFile) -> tuple[bytes, str]:
    filename = file.filename or ""
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail={"code": "invalid_file", "message": "Format non autorisé : utilisez un fichier Excel .xlsx."})
    content = await file.read(MAX_GP_DIRECTORY_BYTES + 1)
    if len(content) > MAX_GP_DIRECTORY_BYTES:
        raise HTTPException(status_code=400, detail={"code": "file_too_large", "message": "Le fichier dépasse la taille maximale autorisée (10 Mo)."})
    return content, filename


@router.post(
    "/gp-directory/preview",
    response_model=GpDirectoryPreviewRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
async def preview_gp_directory(file: UploadFile = File(...), agency_mappings: str = Form(default="{}"), db: Session = Depends(get_db)):
    content, filename = await _read_gp_directory_file(file)
    try:
        mappings = json.loads(agency_mappings or "{}")
        if not isinstance(mappings, dict):
            raise ValueError("Les correspondances d'agences sont invalides.")
        return build_gp_directory_preview(db, content, filename, {str(key): int(value) for key, value in mappings.items()})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "gp_directory_invalid", "message": str(exc)}) from exc


@router.post(
    "/gp-directory/confirm",
    response_model=GpDirectoryImportResult,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
async def confirm_gp_directory(file: UploadFile = File(...), agency_mappings: str = Form(default="{}"), db: Session = Depends(get_db), actor: User = Depends(get_current_user)):
    content, filename = await _read_gp_directory_file(file)
    try:
        mappings = json.loads(agency_mappings or "{}")
        if not isinstance(mappings, dict):
            raise ValueError("Les correspondances d'agences sont invalides.")
        result = confirm_gp_directory_import(db, actor, content, filename, {str(key): int(value) for key, value in mappings.items()})
        db.commit()
        return result
    except HTTPException:
        db.rollback()
        raise
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail={"code": "gp_directory_invalid", "message": str(exc)}) from exc
    except Exception:
        db.rollback()
        logger.exception("GP directory import failed")
        raise HTTPException(status_code=500, detail={"code": "gp_directory_import_failed", "message": "L'import a échoué. Aucune donnée n'a été modifiée."})


@router.get(
    "/agent-matricules",
    response_model=AgentMatriculeAdminPage,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN]))],
)
def get_agent_matricules(
    q: str | None = Query(default=None, max_length=255),
    agency_id: int | None = None,
    missing_only: bool = False,
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
):
    limit, offset = page
    return list_agent_matricules(
        db, query_text=q, agency_id=agency_id, missing_only=missing_only, limit=limit, offset=offset
    )


@router.put(
    "/agent-matricules/{agent_id}",
    response_model=AgentMatriculeAdminRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.ADMIN]))],
)
def save_agent_matricule(
    agent_id: int,
    payload: AgentMatriculeUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        result = update_agent_matricule(
            db,
            agent_id=agent_id,
            matricule=payload.matricule,
            clear=payload.clear,
            expected_updated_at=payload.expected_updated_at,
            actor=actor,
        )
        db.commit()
        return result
    except MatriculeError as exc:
        db.rollback()
        status_code = status.HTTP_404_NOT_FOUND if exc.code == "agent_not_found" else (
            status.HTTP_409_CONFLICT if exc.code in {"matricule_duplicate", "matricule_concurrent_update"} else status.HTTP_422_UNPROCESSABLE_ENTITY
        )
        raise HTTPException(status_code=status_code, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get(
    "/gp-active",
    response_model=Page[GpActiveAgentRead],
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def get_active_gp_agents(
    q: str | None = Query(default=None, max_length=255),
    agency_id: int | None = None,
    is_active: bool | None = Query(default=True),
    include_inactive: bool = Query(default=False),
    page: tuple[int, int] = Depends(pagination),
    db: Session = Depends(get_db),
):
    limit, offset = page
    status_filter = None if include_inactive else is_active
    return list_active_gp_agents(db, query_text=q, agency_id=agency_id, is_active=status_filter, limit=limit, offset=offset)


@router.get(
    "/gp-active/export.xlsx",
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def export_active_gp_agents(
    q: str | None = Query(default=None, max_length=255),
    agency_id: int | None = None,
    db: Session = Depends(get_db),
):
    rows = list_all_active_gp_agents(db, query_text=q, agency_id=agency_id)
    columns = [
        ("agent_id", "IDENTIFIANT AGENT", "int"),
        ("matricule", "MATRICULE", "text"),
        ("agent_name", "NOM COMPLET", "text"),
        ("agency_name", "AGENCE", "text"),
        ("logins", "LOGIN(S)", "text"),
        ("account_statuses", "STATUT COMPTE", "text"),
        ("status", "STATUT GP", "text"),
        ("source", "SOURCE MATRICULE", "text"),
    ]
    export_rows = [
        {
            **row,
            "logins": ", ".join(row.get("logins") or []) or "Aucun compte",
            "account_statuses": ", ".join(row.get("account_statuses") or []) or "—",
            "status": "ACTIF",
        }
        for row in rows
    ]
    subtitle = "Référentiel complet des GP actifs"
    if q or agency_id:
        subtitle += " · Export filtré selon les critères sélectionnés"
    buffer = _styled_excel_buffer(
        title="MicroCred - Gestion des GP actifs",
        subtitle=subtitle,
        columns=columns,
        rows=export_rows,
        enable_filter=True,
    )
    filename = f"Liste_GP_Actifs_{date.today().isoformat()}.xlsx"
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/gp-active",
    response_model=GpActiveAgentRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def create_active_gp_agent(
    payload: GpActiveAgentCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        result = create_active_gp(
            db,
            actor=actor,
            agent_name=payload.agent_name,
            agency_id=payload.agency_id,
            matricule=payload.matricule,
        )
        db.commit()
        return result
    except GpActiveAgentError as exc:
        db.rollback()
        code_to_status = {"duplicate_agent": 409, "matricule_duplicate": 409, "invalid_agency": 400}
        raise HTTPException(status_code=code_to_status.get(exc.code, 422), detail={"code": exc.code, "message": str(exc)}) from exc


@router.put(
    "/gp-active/{agent_id}",
    response_model=GpActiveAgentRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def update_active_gp_agent(
    agent_id: int,
    payload: GpActiveAgentUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        result = update_active_gp(
            db,
            actor=actor,
            agent_id=agent_id,
            agent_name=payload.agent_name,
            agency_id=payload.agency_id,
            matricule=payload.matricule,
            expected_updated_at=payload.expected_updated_at,
        )
        db.commit()
        return result
    except GpActiveAgentError as exc:
        db.rollback()
        code_to_status = {"agent_not_found": 404, "duplicate_agent": 409, "matricule_duplicate": 409, "concurrent_update": 409, "agency_account_mismatch": 409, "invalid_agency": 400}
        raise HTTPException(status_code=code_to_status.get(exc.code, 422), detail={"code": exc.code, "message": str(exc)}) from exc


@router.post(
    "/gp-active/{agent_id}/deactivate",
    response_model=GpActiveAgentRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def deactivate_active_gp_agent(
    agent_id: int,
    payload: GpActiveAgentDeactivate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        result = deactivate_active_gp(db, actor=actor, agent_id=agent_id, confirmation=payload.confirmation)
        db.commit()
        return result
    except GpActiveAgentError as exc:
        db.rollback()
        code_to_status = {"agent_not_found": 404, "confirmation_required": 422, "already_inactive": 409}
        raise HTTPException(status_code=code_to_status.get(exc.code, 422), detail={"code": exc.code, "message": str(exc)}) from exc


@router.post(
    "/gp-active/{agent_id}/reactivate",
    response_model=GpActiveAgentRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def reactivate_gp_agent(
    agent_id: int,
    payload: GpActiveAgentReactivate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    try:
        result = reactivate_gp(db, actor=actor, agent_id=agent_id, confirmation=payload.confirmation)
        db.commit()
        return result
    except GpActiveAgentError as exc:
        db.rollback()
        code_to_status = {"agent_not_found": 404, "confirmation_required": 422, "already_active": 409}
        raise HTTPException(status_code=code_to_status.get(exc.code, 422), detail={"code": exc.code, "message": str(exc)}) from exc


@router.get(
    "/agent-lifecycle-sync/preview",
    response_model=AgentLifecyclePreviewRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def get_agent_lifecycle_preview(db: Session = Depends(get_db)):
    """Read-only comparison of active identities with the latest CURRENT_STATE."""
    return build_agent_lifecycle_preview(db)


@router.post(
    "/agent-lifecycle-sync/retire",
    response_model=AgentLifecycleRetireResult,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def retire_agents_from_current_state(
    payload: AgentLifecycleRetireRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if payload.confirmation.strip() != "RETIRER LES AGENTS":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "retirement_confirmation_required", "message": "Saisissez exactement « RETIRER LES AGENTS » pour confirmer."},
        )
    try:
        result = retire_confirmed_agents(
            db,
            agent_ids=payload.agent_ids,
            expected_current_state_batch_id=payload.current_state_batch_id,
            actor=actor,
        )
        db.commit()
        return result
    except AgentLifecycleError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.delete(
    "/gp-mcr-audit/missing-accounts",
    response_model=GpMcrAuditMissingAccountDeleteResult,
    status_code=200,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def delete_missing_gp_mcr_accounts(
    payload: GpMcrAuditMissingAccountDeleteRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if not payload.account_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "code": "gp_mcr_no_selection",
                "message": "Aucun compte selectionne pour la suppression.",
            },
        )
    return delete_gp_accounts_from_mcr_audit(
        db, actor, account_ids=payload.account_ids
    )


@router.get(
    "/login-audit",
    response_model=LoginAuditDashboardRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def get_login_audit(
    user_id: int | None = None,
    role: UserRole | None = Query(default=None),
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    return build_login_audit_dashboard(
        db,
        user_id=user_id,
        role=role,
        date_from=date_from,
        date_to=date_to,
    )


def _login_audit_export_columns():
    return [
        ("full_name", "UTILISATEUR", "text"),
        ("email", "EMAIL", "text"),
        ("role", "ROLE", "text"),
        ("login_date", "DATE", "date"),
        ("login_hour", "HEURE", "text"),
        ("ip_address", "ADRESSE IP", "text"),
        ("user_agent", "USER AGENT", "text"),
        ("connection_count", "NB CONNEXIONS", "int"),
    ]


def _login_audit_export_payload(
    db: Session,
    *,
    user_id: int | None,
    role: UserRole | None,
    date_from: date | None,
    date_to: date | None,
):
    dashboard = build_login_audit_dashboard(
        db,
        user_id=user_id,
        role=role,
        date_from=date_from,
        date_to=date_to,
    )
    rows = []
    for row in dashboard["rows"]:
        rows.append(
            {
                **row,
                "role": row["role"].value if hasattr(row["role"], "value") else str(row["role"]),
            }
        )
    subtitle_parts = [f"Total connexions: {dashboard['total_connections']}"]
    if user_id:
        subtitle_parts.append(f"Utilisateur #{user_id}")
    if role:
        subtitle_parts.append(f"Role: {role.value}")
    if date_from or date_to:
        subtitle_parts.append(f"Periode: {date_from or '-'} -> {date_to or '-'}")
    return " | ".join(subtitle_parts), rows


@router.get(
    "/login-audit.xlsx",
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def export_login_audit_excel(
    user_id: int | None = None,
    role: UserRole | None = Query(default=None),
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    subtitle, rows = _login_audit_export_payload(
        db,
        user_id=user_id,
        role=role,
        date_from=date_from,
        date_to=date_to,
    )
    buffer = _styled_excel_buffer(
        title="MicroCred - Audit des connexions",
        subtitle=subtitle,
        columns=_login_audit_export_columns(),
        rows=rows,
    )
    return StreamingResponse(
        buffer,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=login_audit.xlsx"},
    )


@router.get(
    "/login-audit.pdf",
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def export_login_audit_pdf(
    user_id: int | None = None,
    role: UserRole | None = Query(default=None),
    date_from: date | None = None,
    date_to: date | None = None,
    db: Session = Depends(get_db),
):
    subtitle, rows = _login_audit_export_payload(
        db,
        user_id=user_id,
        role=role,
        date_from=date_from,
        date_to=date_to,
    )
    buffer = _styled_pdf_buffer(
        title="MicroCred - Audit des connexions",
        subtitle=subtitle,
        columns=_login_audit_export_columns(),
        rows=rows,
    )
    return StreamingResponse(
        buffer,
        media_type="application/pdf",
        headers={"Content-Disposition": "attachment; filename=login_audit.pdf"},
    )


@router.post(
    "",
    response_model=UserProvisionRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    _assert_support_role_assignment_allowed(actor, payload.role)
    if db.scalar(select(User).where(User.email == payload.email)):
        raise HTTPException(status_code=409, detail={"code": "duplicate_user", "message": "Email already exists"})
    if payload.agency_id is not None and not db.get(Agency, payload.agency_id):
        raise HTTPException(status_code=400, detail={"code": "invalid_agency", "message": "Agency not found"})
    _validate_role_assignment(db, payload.role, payload.agency_id, payload.agent_id)
    profile = _resolve_custom_access_profile(
        db, payload.custom_access_profile_id, role=payload.role, actor=actor
    )
    if payload.role == UserRole.PORTFOLIO_MANAGER:
        _ensure_unique_portfolio_account(db, payload.agent_id)
    user = User(
        email=payload.email,
        full_name=payload.full_name,
        role=payload.role,
        agency_id=payload.agency_id,
        agent_id=payload.agent_id,
        custom_access_profile_id=profile.id if profile else None,
        hashed_password="",
        is_active=True,
        must_change_password=True,
    )
    if payload.role == UserRole.PORTFOLIO_MANAGER:
        temporary_password = _set_temporary_password(user)
        generated_password = True
    else:
        if not payload.initial_password:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "initial_password_required",
                    "message": "Le mot de passe initial est obligatoire pour ce profil.",
                },
            )
        temporary_password = _set_temporary_password(user, payload.initial_password)
        generated_password = False
    db.add(user)
    db.commit()
    db.refresh(user)
    record_support_action(
        db,
        actor=actor,
        action="user_create",
        result="success",
        request=request,
        target_type="user",
        target_id=str(user.id),
        target_label=user.email,
        details={"role": user.role.value},
    )
    db.commit()
    return UserProvisionRead(
        user=UserRead.model_validate(user),
        temporary_password=temporary_password if actor.role == UserRole.SUPER_ADMIN else None,
        generated_password=generated_password,
    )


@router.put(
    "/{user_id}",
    response_model=UserRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found"})
    _assert_support_user_target_allowed(actor, user)
    data = payload.model_dump(exclude_unset=True)
    if actor.role == UserRole.SUPPORT and actor.id == user.id and "role" in data and data["role"] != user.role:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_role_change_forbidden", "message": "Le profil Support ne peut pas modifier son propre role."},
        )
    if "email" in data and data["email"] != user.email:
        if db.scalar(select(User).where(User.email == data["email"], User.id != user_id)):
            raise HTTPException(status_code=409, detail={"code": "duplicate_user", "message": "Email already exists"})
    next_role = data.get("role", user.role)
    next_agency_id = data.get("agency_id", user.agency_id)
    next_agent_id = data.get("agent_id", user.agent_id)
    next_is_active = data.get("is_active", user.is_active)
    _assert_support_role_assignment_allowed(actor, next_role)
    _ensure_last_super_admin_role_preserved(db, user, next_role)
    _ensure_last_active_super_admin_preserved(db, user, next_is_active)
    if next_agency_id is not None and not db.get(Agency, next_agency_id):
        raise HTTPException(status_code=400, detail={"code": "invalid_agency", "message": "Agency not found"})
    _validate_role_assignment(db, next_role, next_agency_id, next_agent_id)
    # A custom profile is a SUPER_ADMIN-managed scope.  Do not make ordinary
    # account edits fail merely because the user already has an inactive
    # profile: only an explicit profile change is validated/reassigned here.
    profile = None
    if "custom_access_profile_id" in data:
        profile = _resolve_custom_access_profile(
            db,
            data["custom_access_profile_id"],
            role=next_role,
            actor=actor,
        )
    elif next_role == UserRole.SUPER_ADMIN and user.custom_access_profile_id is not None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "super_admin_custom_profile_forbidden",
                "message": "Retirez le profil personnalise avant de promouvoir cet utilisateur Super Admin.",
            },
        )
    if next_role == UserRole.PORTFOLIO_MANAGER:
        _ensure_unique_portfolio_account(db, next_agent_id, exclude_user_id=user_id)
    for key, value in data.items():
        setattr(user, key, value)
    if "custom_access_profile_id" in data:
        user.custom_access_profile_id = profile.id if profile else None
    db.commit()
    db.refresh(user)
    record_support_action(
        db,
        actor=actor,
        action="user_update",
        result="success",
        request=request,
        target_type="user",
        target_id=str(user.id),
        target_label=user.email,
        details={"updated_fields": sorted(data.keys())},
    )
    db.commit()
    return user


@router.delete(
    "/{user_id}",
    response_model=Message,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found"})
    _assert_support_user_target_allowed(actor, user)
    if actor.id == user.id:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_delete_forbidden", "message": "Cannot delete your own account"},
        )
    _ensure_last_super_admin_not_deleted(db, user)
    # A login account and its Agent fiche are deliberately independent.  A
    # requested account deletion revokes access by deleting this User only;
    # it must never delete, deactivate or merge the Agent record and its
    # historical portfolio/credit references.
    db.execute(delete(RefreshToken).where(RefreshToken.user_id == user.id))
    db.execute(
        delete(PasswordSetupToken).where(
            (PasswordSetupToken.user_id == user.id)
            | (PasswordSetupToken.issued_by_user_id == user.id)
        )
    )
    db.execute(delete(BonusResult).where(BonusResult.user_id == user.id))
    db.execute(delete(Complaint).where(Complaint.user_id == user.id))
    db.delete(user)
    db.flush()

    record_support_action(
        db,
        actor=actor,
        action="user_delete",
        result="success",
        request=request,
        target_type="user",
        target_id=str(user_id),
        target_label=user.email,
        details={"deleted_agent_id": None},
    )
    db.commit()
    logger.info(
        "User account deleted actor_id=%s actor_role=%s deleted_user_id=%s deleted_agent_id=%s",
        actor.id,
        actor.role.value,
        user_id,
        None,
    )
    return Message(message="Utilisateur supprime definitivement.")


@router.patch(
    "/{user_id}/status",
    response_model=UserRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def set_user_status(
    user_id: int,
    payload: UserStatusUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found"})
    _assert_support_user_target_allowed(actor, user)
    if actor.id == user.id:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_status_forbidden", "message": "Cannot change your own active status"},
        )
    _ensure_last_active_super_admin_preserved(db, user, payload.is_active)
    user.is_active = payload.is_active
    record_support_action(
        db,
        actor=actor,
        action="user_status_update",
        result="success",
        request=request,
        target_type="user",
        target_id=str(user.id),
        target_label=user.email,
        details={"is_active": payload.is_active},
    )
    db.commit()
    db.refresh(user)
    return user


@router.post(
    "/auto-create-agents",
    response_model=AgentAccountProvisionResult,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def auto_create_agent_users(
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    accounts = ensure_agent_accounts(db, issue_credentials=True)
    if actor.role == UserRole.SUPPORT:
        accounts = [{**account, "temporary_password": None} for account in accounts]
    record_support_action(
        db,
        actor=actor,
        action="auto_create_agent_users",
        result="success",
        request=request,
        target_type="batch",
        target_label="portfolio_manager_accounts",
        details={"provisioned_count": len(accounts)},
    )
    db.commit()
    return AgentAccountProvisionResult(
        accounts=accounts,
        created_count=sum(1 for account in accounts if account.get("created")),
        provisioned_count=len(accounts),
    )


@router.post(
    "/gp-mcr-audit/provision-account",
    response_model=GpAccountProvisionResult,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def provision_single_gp_account_endpoint(
    payload: GpAccountProvisionRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    result = provision_single_gp_account(db, payload.agent_name, issue_credentials=True)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "code": "gp_account_not_found",
                "message": f"Aucun compte GP correspondant a ete trouve pour l'agent '{payload.agent_name}'.",
            },
        )
    account = AgentAccountProvisionRead(
        user_id=result["user_id"],
        email=result["email"],
        full_name=result["full_name"],
        agent_id=result["agent_id"],
        agency_id=result["agency_id"],
        temporary_password=result["temporary_password"] if actor.role != UserRole.SUPPORT else None,
        created=result["created"],
    )
    record_support_action(
        db,
        actor=actor,
        action="provision_gp_account",
        result="success",
        request=request,
        target_type="agent",
        target_label=payload.agent_name,
        details={"user_id": result["user_id"], "created": result["created"]},
    )
    db.commit()
    return GpAccountProvisionResult(
        account=account,
        created=result["created"],
        provisionned=True,
        temporary_password=account.temporary_password,
    )


@router.post(
    "/gp-mcr-audit/provision-accounts",
    response_model=GpAccountBatchProvisionResult,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def batch_provision_gp_accounts_endpoint(
    payload: GpAccountBatchProvisionRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    result = batch_provision_gp_accounts(db, payload.agent_names, issue_credentials=True)
    accounts = []
    for account_data in result["accounts"]:
        accounts.append(
            AgentAccountProvisionRead(
                user_id=account_data["user_id"],
                email=account_data["email"],
                full_name=account_data["full_name"],
                agent_id=account_data["agent_id"],
                agency_id=account_data["agency_id"],
                temporary_password=account_data["temporary_password"] if actor.role != UserRole.SUPPORT else None,
                created=account_data["created"],
            )
        )
    record_support_action(
        db,
        actor=actor,
        action="provision_gp_accounts_batch",
        result="success",
        request=request,
        target_type="agent_batch",
        target_label=f"{len(result['accounts'])} accounts",
        details={"provisioned_count": len(accounts), "skipped_count": result["skipped_count"]},
    )
    db.commit()
    return GpAccountBatchProvisionResult(
        accounts=accounts,
        created_count=result["created_count"],
        provisioned_count=result["provisioned_count"],
        skipped_count=result["skipped_count"],
        skipped_agent_names=result["skipped_agent_names"],
    )


@router.post(
    "/{user_id}/reset-password",
    response_model=PasswordResetRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN, UserRole.SUPPORT]))],
)
def reset_user_password(
    user_id: int,
    payload: PasswordResetRequest | None = None,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
    request: Request = None,
):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "User not found"})
    _assert_support_user_target_allowed(actor, user)
    if actor.id == user.id:
        raise HTTPException(
            status_code=400,
            detail={"code": "self_reset_forbidden", "message": "Cannot reset your own password from this screen"},
        )
    temporary_password = _set_temporary_password(user, payload.temporary_password if payload else None)
    revoke_all_refresh_tokens(db, user.id)
    record_support_action(
        db,
        actor=actor,
        action="password_reset",
        result="success",
        request=request,
        target_type="user",
        target_id=str(user.id),
        target_label=user.email,
        details={"generated_password": not bool(payload and payload.temporary_password)},
    )
    db.commit()
    db.refresh(user)
    return PasswordResetRead(
        user=UserRead.model_validate(user),
        temporary_password=temporary_password if actor.role == UserRole.SUPER_ADMIN else None,
        generated_password=not bool(payload and payload.temporary_password),
    )
