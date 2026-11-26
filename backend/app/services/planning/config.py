from copy import deepcopy

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.planning_defaults import DEFAULT_PLANNING_CONFIG
from app.models.planning_entities import PlanningRuleAudit, PlanningRuleConfig


def resolve_config(config: dict | None) -> dict:
    """Complete a stored configuration without mutating its historical row."""
    resolved = deepcopy(DEFAULT_PLANNING_CONFIG)
    if not isinstance(config, dict):
        return resolved

    for key, value in config.items():
        if isinstance(value, dict) and isinstance(resolved.get(key), dict):
            resolved[key].update(deepcopy(value))
        else:
            resolved[key] = deepcopy(value)
    return resolved


def validate_config(config: dict) -> None:
    if not isinstance(config, dict):
        raise ValueError("La configuration doit être un objet JSON")
    allowed_keys = {
        "weights", "normalization", "par_bands", "priority_thresholds",
        "recommended_actions", "mappings", "restructuration_values",
        "comparison_gap_warning_days", "business_rules",
    }
    unknown = set(config) - allowed_keys
    if unknown:
        raise ValueError(f"Paramètres non pris en charge : {', '.join(sorted(unknown))}")
    weights = config.get("weights", {})
    expected = set(DEFAULT_PLANNING_CONFIG["weights"])
    if set(weights) != expected or any(float(value) < 0 for value in weights.values()):
        raise ValueError("Les poids doivent contenir les huit composantes et être positifs")
    if round(sum(float(value) for value in weights.values()), 6) != 100:
        raise ValueError("La somme des poids doit être égale à 100 %")
    priorities = config.get("priority_thresholds", {})
    priority_values = [float(priorities.get(key, -1)) for key in ("p1", "p2", "p3", "p4")]
    if any(value < 0 or value > 100 for value in priority_values) or not all(a > b for a, b in zip(priority_values, priority_values[1:])):
        raise ValueError("Les seuils P1 à P4 doivent décroître strictement entre 0 et 100")
    for key in ("dpd_max", "glp_max", "due_max", "evolution_max"):
        if float(config.get("normalization", {}).get(key, 0)) <= 0:
            raise ValueError(f"{key} doit être supérieur à zéro")
    neutral_missing = float(config.get("normalization", {}).get("neutral_missing", -1))
    if not 0 <= neutral_missing <= 100:
        raise ValueError("neutral_missing doit être compris entre 0 et 100")
    gap_days = float(config.get("comparison_gap_warning_days", -1))
    if gap_days < 0 or gap_days > 365:
        raise ValueError("comparison_gap_warning_days doit être compris entre 0 et 365")
    bands = config.get("par_bands", [])
    bounds = [band.get("max") for band in bands[:-1]]
    if not bands or bands[-1].get("max") is not None or bounds != sorted(bounds) or len(set(bounds)) != len(bounds) or any(x is None for x in bounds):
        raise ValueError("Les seuils PAR doivent être croissants et finir par une borne ouverte")
    if any(not isinstance(band.get("label"), str) or not band.get("label") for band in bands):
        raise ValueError("Chaque tranche PAR doit conserver un code technique non vide")
    rules = config.get("business_rules", {})
    expected_rules = set(DEFAULT_PLANNING_CONFIG["business_rules"])
    if set(rules) != expected_rules:
        raise ValueError("La configuration doit contenir tous les seuils métier du Planning")
    nullable_rate_rules = {"repayment_rate_max_p1", "repayment_rate_max_p2"}
    numeric_rules = {}
    for key, value in rules.items():
        if key in nullable_rate_rules and value is None:
            continue
        try:
            numeric_rules[key] = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"business_rules.{key} doit etre numerique") from exc
    if any(value < 0 for value in numeric_rules.values()):
        raise ValueError("Les seuils métier doivent être positifs ou nuls")
    if numeric_rules["repayment_rate_drop_p1"] <= numeric_rules["repayment_rate_drop_p2"]:
        raise ValueError("Le seuil de baisse P1 doit être supérieur au seuil P2")
    rate_p1 = rules.get("repayment_rate_max_p1")
    rate_p2 = rules.get("repayment_rate_max_p2")
    if (rate_p1 is None) != (rate_p2 is None):
        raise ValueError("Les deux seuils maximum de taux doivent être renseignés ensemble")
    if rate_p1 is not None and not (
        0 <= numeric_rules["repayment_rate_max_p1"]
        < numeric_rules["repayment_rate_max_p2"]
        <= 100
    ):
        raise ValueError("Les seuils du taux de remboursement doivent respecter 0 <= P1 < P2 <= 100")
    if numeric_rules["schedule_remaining_p1"] <= numeric_rules["schedule_remaining_p2"]:
        raise ValueError("Le montant Schedule P1 doit être supérieur au montant P2")
    if not (
        0 < numeric_rules["schedule_remaining_max_p1"]
        < numeric_rules["schedule_remaining_max_p2"]
    ):
        raise ValueError("Les seuils maximum du reste Schedule P1/P2 doivent respecter 0 < P1 < P2")
    if numeric_rules["dpd_p1_max"] >= numeric_rules["dpd_p2_max"]:
        raise ValueError("La borne DPD P1 doit être inférieure à la borne P2")
    if numeric_rules["par30_risk_p1_days"] >= numeric_rules["par30_risk_p2_days"]:
        raise ValueError("Le risque PAR30 P1 doit être plus proche de PAR30 que le risque P2")
    if not 1 <= numeric_rules["planning_exit_dpd"] <= 365:
        raise ValueError("La sortie du Planning doit être comprise entre 1 et 365 jours")


def ensure_default_config(db: Session) -> PlanningRuleConfig:
    active = db.scalar(select(PlanningRuleConfig).where(PlanningRuleConfig.is_active.is_(True)).order_by(PlanningRuleConfig.version.desc()))
    if active:
        changed = _remove_legacy_options(active.config)
        if "business_rules" not in active.config:
            active.config["business_rules"] = deepcopy(DEFAULT_PLANNING_CONFIG["business_rules"])
            changed = True
        if changed:
            flag_modified(active, "config")
        return active
    row = PlanningRuleConfig(version=1, config=deepcopy(DEFAULT_PLANNING_CONFIG), is_active=True, comment="Configuration provisoire initiale")
    db.add(row)
    db.flush()
    return row


def create_config_version(db: Session, config: dict, user_id: int, comment: str | None = None) -> PlanningRuleConfig:
    config = resolve_config(config)
    _remove_legacy_options(config)
    validate_config(config)
    previous = db.scalar(
        select(PlanningRuleConfig)
        .where(PlanningRuleConfig.is_active.is_(True))
        .order_by(PlanningRuleConfig.version.desc())
    )
    db.query(PlanningRuleConfig).filter(PlanningRuleConfig.is_active.is_(True)).update({"is_active": False}, synchronize_session=False)
    version = (db.scalar(select(PlanningRuleConfig.version).order_by(PlanningRuleConfig.version.desc())) or 0) + 1
    row = PlanningRuleConfig(version=version, config=config, is_active=True, created_by_user_id=user_id, comment=comment)
    db.add(row)
    db.flush()
    db.add(PlanningRuleAudit(
        rule_config_id=row.id,
        operation="UPDATE" if previous else "CREATE",
        previous_config=deepcopy(previous.config) if previous else None,
        new_config=deepcopy(config),
        changed_by_user_id=user_id,
        comment=comment,
    ))
    return row


def _remove_legacy_options(config: dict) -> bool:
    changed = "exit_par30" in config
    config.pop("exit_par30", None)
    actions = config.get("recommended_actions")
    if isinstance(actions, dict) and "exit_critical" in actions:
        del actions["exit_critical"]
        changed = True
    return changed
