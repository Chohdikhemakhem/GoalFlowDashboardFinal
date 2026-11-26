from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.models.entities import User
from app.models.enums import UserRole
from app.schemas.module_visibility import ModuleVisibilityRead, ModuleVisibilityUpdate
from app.services.module_visibility import (
    MODULE_DEFINITION_BY_KEY,
    list_module_visibility,
    set_module_visibility,
)

router = APIRouter(prefix="/module-visibility", tags=["module-visibility"])


@router.get("", response_model=list[ModuleVisibilityRead])
def get_module_visibility(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    # Any authenticated user may read the switches so the central navigation
    # can apply them. Only Super Admin can mutate them below.
    return list_module_visibility(db)


@router.patch(
    "/{module_key}",
    response_model=ModuleVisibilityRead,
    dependencies=[Depends(require_roles([UserRole.SUPER_ADMIN]))],
)
def update_module_visibility(
    module_key: str,
    payload: ModuleVisibilityUpdate,
    db: Session = Depends(get_db),
    actor: User = Depends(get_current_user),
):
    if module_key not in MODULE_DEFINITION_BY_KEY:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "unknown_module", "message": "Module inconnu."},
        )
    item = set_module_visibility(
        db,
        module_key,
        is_visible=payload.is_visible,
        updated_by_user_id=actor.id,
    )
    db.commit()
    db.refresh(item)
    return item
