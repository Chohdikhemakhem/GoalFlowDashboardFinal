from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ModuleVisibilityRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    module_key: str
    module_name: str
    description: str
    is_visible: bool
    updated_at: datetime | None = None
    updated_by_user_id: int | None = None


class ModuleVisibilityUpdate(BaseModel):
    is_visible: bool = Field(..., description="Visible pour les profils non Super Admin")
