import re

from sqlalchemy import func


_AGENT_NAME_SEPARATOR_RE = re.compile(r"[,\.\s]+")


def normalize_agent_name(value: str | None) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    tokens = [token for token in _AGENT_NAME_SEPARATOR_RE.split(text) if token]
    return ".".join(tokens)


def normalized_agent_name_key(value: str | None) -> str:
    return normalize_agent_name(value).upper()


def normalized_agent_name_expression(column):
    expr = func.upper(func.coalesce(column, ""))
    expr = func.replace(expr, ",", ".")
    expr = func.replace(expr, " ", ".")
    for _ in range(4):
        expr = func.replace(expr, "..", ".")
    return expr


# These references are the explicit business decisions supplied for the
# current reconciliation.  They are deliberately kept separate from the
# generic name normalisation: an unknown homonym must remain ambiguous until
# a human confirms it.
CANONICAL_AGENT_REFERENCES: dict[str, dict[str, str | bool]] = {
    normalized_agent_name_key("ABD.ERRAOUF.BOUALLEGUE"): {"agency_name": "AGENCE SOUSSE", "is_active": True},
    normalized_agent_name_key("ABIR.BEN.HOUIDI"): {"agency_name": "AGENCE ARIANA", "is_active": True},
    normalized_agent_name_key("ANWAR.FERCHICHI"): {"agency_name": "AGENCE BEJA", "is_active": True},
    normalized_agent_name_key("Abdesslem.Ltaief"): {"agency_name": "AGENCE GABES", "is_active": True},
    normalized_agent_name_key("HELA.MANAI"): {"agency_name": "AGENCE EZAHROUNI", "is_active": True},
    normalized_agent_name_key("IMEN.HASNAOUI"): {"agency_name": "AGENCE ARIANA", "is_active": True},
    normalized_agent_name_key("MAHDI.HAMDI"): {"agency_name": "AGENCE JENDOUBA", "is_active": True},
    normalized_agent_name_key("MARWA.MEZZI"): {"agency_name": "AGENCE DJERBA", "is_active": True},
    normalized_agent_name_key("MERYAM.DSOULI"): {"agency_name": "AGENCE BEN AROUS", "is_active": True},
    normalized_agent_name_key("Manel.Touati"): {"agency_name": "AGENCE TOZEUR", "is_active": True},
    normalized_agent_name_key("Mohamed.BenAlia"): {"agency_name": "AGENCE BEN AROUS", "is_active": True},
    normalized_agent_name_key("NADA.RBAIA"): {"agency_name": "AGENCE KEF", "is_active": True},
    normalized_agent_name_key("Bouthaina.Amroussi"): {"agency_name": "AGENCE TCV", "is_active": False},
}


def canonical_agent_reference(name: str | None) -> dict[str, str | bool] | None:
    """Return an explicitly approved reference, never infer one by name alone."""
    return CANONICAL_AGENT_REFERENCES.get(normalized_agent_name_key(name))


def canonical_reference_agency_key(name: str | None) -> str:
    reference = canonical_agent_reference(name)
    return normalized_agent_name_key(str(reference.get("agency_name"))) if reference else ""
