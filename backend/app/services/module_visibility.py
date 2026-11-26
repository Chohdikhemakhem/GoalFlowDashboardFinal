from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import ModuleVisibility


@dataclass(frozen=True)
class ModuleDefinition:
    key: str
    name: str
    description: str


# This list is the single registry used for administration and navigation.
# Role permissions remain separate and are still enforced by each endpoint.
MODULE_DEFINITIONS: tuple[ModuleDefinition, ...] = (
    ModuleDefinition("dashboard", "Dashboard", "Indicateurs, portefeuille et graphiques de pilotage."),
    ModuleDefinition("restructured", "Suivi restructurés / consolidés", "Suivi opérationnel des crédits restructurés et consolidés."),
    ModuleDefinition("orphaned", "Orphelines", "Suivi des crédits orphelins selon le référentiel des GP actifs."),
    ModuleDefinition("planning", "Planning", "Planning hebdomadaire, actions et visites."),
    ModuleDefinition("taeg", "TAEG", "Analyse des taux effectifs et conformité ACM."),
    ModuleDefinition("teg", "Simulateur TEG", "Simulation du TEG selon les règles ACM."),
    ModuleDefinition("import", "Importation", "Import des MCR, historiques et référentiels."),
    ModuleDefinition("targets", "Objectifs", "Gestion des objectifs agence et portefeuille."),
    ModuleDefinition("par-reduction", "Suivi baisse PAR", "Suivi des réductions PAR par cohorte."),
    ModuleDefinition("par-reduction-targets", "Objectifs de baisse PAR", "Objectifs de réduction PAR."),
    ModuleDefinition("bonus", "Bonus", "Calcul et suivi des bonus."),
    ModuleDefinition("users", "Utilisateurs", "Comptes, rôles, matricules et accès."),
    ModuleDefinition("configuration", "Configuration", "Paramètres techniques et métier."),
)

MODULE_DEFINITION_BY_KEY = {item.key: item for item in MODULE_DEFINITIONS}


def ensure_default_module_visibility(db: Session) -> list[ModuleVisibility]:
    """Insert missing switches without changing existing administrator choices."""
    existing = {
        item.module_key: item
        for item in db.scalars(select(ModuleVisibility)).all()
    }
    created = []
    for definition in MODULE_DEFINITIONS:
        if definition.key in existing:
            continue
        item = ModuleVisibility(
            module_key=definition.key,
            module_name=definition.name,
            description=definition.description,
            is_visible=True,
        )
        db.add(item)
        created.append(item)
    if created:
        db.flush()
    return [existing.get(item.key) or next(created_item for created_item in created if created_item.module_key == item.key) for item in MODULE_DEFINITIONS]


def list_module_visibility(db: Session) -> list[ModuleVisibility]:
    ensure_default_module_visibility(db)
    rows = db.scalars(
        select(ModuleVisibility).where(
            ModuleVisibility.module_key.in_(MODULE_DEFINITION_BY_KEY)
        )
    ).all()
    by_key = {item.module_key: item for item in rows}
    return [by_key[item.key] for item in MODULE_DEFINITIONS if item.key in by_key]


def module_is_visible(db: Session, module_key: str) -> bool:
    if module_key not in MODULE_DEFINITION_BY_KEY:
        return True
    item = db.scalar(
        select(ModuleVisibility).where(ModuleVisibility.module_key == module_key)
    )
    # A missing row is intentionally fail-open during a rolling deployment;
    # startup initialization will create it with the historical visible state.
    return True if item is None else bool(item.is_visible)


def set_module_visibility(
    db: Session,
    module_key: str,
    *,
    is_visible: bool,
    updated_by_user_id: int,
) -> ModuleVisibility:
    definition = MODULE_DEFINITION_BY_KEY.get(module_key)
    if definition is None:
        raise KeyError(module_key)
    item = db.scalar(
        select(ModuleVisibility).where(ModuleVisibility.module_key == module_key)
    )
    if item is None:
        item = ModuleVisibility(
            module_key=definition.key,
            module_name=definition.name,
            description=definition.description,
        )
        db.add(item)
    item.is_visible = bool(is_visible)
    item.updated_by_user_id = updated_by_user_id
    db.flush()
    return item
