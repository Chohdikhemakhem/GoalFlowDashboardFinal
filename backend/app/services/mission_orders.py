from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import re
import unicodedata
from copy import deepcopy
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import Agency, Agent, User
from app.models.planning_entities import (
    AgentMatricule,
    MissionOrder,
    MissionOrderLine,
    PlanningAction,
    PlanningWeek,
    ReferenceDelegation,
    ReferenceGovernorate,
)
from app.services.agent_identity import normalized_agent_name_key
from app.services.geography import resolve_location
from app.services.planning.weekly import week_start_for


TRAVEL_ACTION_TYPES = frozenset({"VISITE_EFFECTUEE", "DEPLACEMENT", "VISITER"})
MISSION_VISIT_REASONS = (
    "Recouvrement",
    "Visite évaluation",
    "Visite de contrôle",
    "Visite de rappel",
    "Visite post décaissement",
    "Prospection",
    "Évaluation",
)
MISSION_VISIT_REASON_SET = frozenset(MISSION_VISIT_REASONS)
MISSING_MATRICULE_VALUES = {"", "NON TROUVE", "NON TROUVÉ", "N/A", "NA", "NONE"}
WORDPROCESSING_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
PACKAGE_RELATIONSHIPS_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MAIL_MERGE_RELATIONSHIP_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/mailMergeSource"
WORD_NAMESPACES = {"w": WORDPROCESSING_NS}


def normalized_source_name(value: str | None) -> str:
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^A-Za-z0-9]+", ".", value.strip()).strip(".")
    return value.upper()


def is_travel_action(action_type: str | None) -> bool:
    normalized = normalized_source_name(action_type).replace(".", "_")
    return normalized in TRAVEL_ACTION_TYPES


def validate_visit_reason(action_type: str | None, visit_reason: str | None) -> str | None:
    """Validate the selected mission reason without inferring it from the type."""
    if not is_travel_action(action_type):
        return None
    normalized = str(visit_reason or "").strip()
    if normalized not in MISSION_VISIT_REASON_SET:
        raise ValueError("Le motif du déplacement est obligatoire et doit appartenir à la liste autorisée")
    return normalized


def mission_location(db: Session, action_type: str | None, governorate_code: int | None,
                     delegation_code: int | None, client_phone: str | None,
                     visit_reason: str | None = None) -> tuple[str, str, str] | None:
    """Validate structured travel data and return (address, governorate, delegation)."""
    if not is_travel_action(action_type):
        return None
    if str(visit_reason or "").strip() not in {"Prospection", "Évaluation"} and (
        not client_phone or not re.fullmatch(r"\d{8}", str(client_phone))
    ):
        raise ValueError("Le téléphone client doit comporter exactement 8 chiffres")
    governorate, delegation = resolve_location(db, governorate_code, delegation_code)
    return f"{delegation.label}, {governorate.label}", governorate.label, delegation.label


def resolve_configured_path(value: str, *, base: Path | None = None) -> Path:
    candidate = Path(value)
    if candidate.is_absolute():
        return candidate
    roots = [Path.cwd()]
    if base is not None:
        roots.append(base)
    roots.extend([Path(__file__).resolve().parents[3], Path(__file__).resolve().parents[2]])
    for root in roots:
        resolved = root / candidate
        if resolved.exists():
            return resolved
    return roots[0] / candidate


def template_path() -> Path:
    return resolve_configured_path(get_settings().mission_order_template_path)


def storage_dir() -> Path:
    settings = get_settings()
    candidate = Path(settings.mission_order_storage_dir)
    if candidate.is_absolute():
        return candidate
    return Path(__file__).resolve().parents[2] / candidate


def _clean_matricule(value) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return None if value.upper() in MISSING_MATRICULE_VALUES else value


def _looks_like_person_name(value) -> bool:
    normalized = normalized_source_name(value)
    return bool(normalized) and any(character.isalpha() for character in normalized)


def _looks_like_matricule(value) -> bool:
    cleaned = _clean_matricule(value)
    return bool(cleaned) and not _looks_like_person_name(cleaned)


def _excel_candidates(path: Path) -> dict[str, list[dict]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    candidates: dict[str, list[dict]] = defaultdict(list)
    for sheet in workbook.worksheets:
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            continue
        headers = [str(value or "").strip().lower() for value in rows[0]]
        if sheet.title == "Feuil1":
            name_index = next((i for i, h in enumerate(headers) if h == "name"), 1)
            id_index = next((i for i, h in enumerate(headers) if h.strip() == "id"), 0)
            matricule_index = next((i for i, h in enumerate(headers) if "matricule" in h), 2)
        else:
            name_index = next((i for i, h in enumerate(headers) if "agent recherch" in h), 2)
            id_index = next((i for i, h in enumerate(headers) if "initial" in h), 1)
            matricule_index = next((i for i, h in enumerate(headers) if "matricule" in h), 3)
            # Feuil2 has shifted headers in the supplied workbook: the column
            # labelled "Agent recherché" contains numeric source IDs, while
            # the next column contains the names and the last column contains
            # the matricules. Validate the data values instead of trusting the
            # misleading header positions.
            data_rows = rows[1:]
            if not any(name_index < len(row) and _looks_like_person_name(row[name_index]) for row in data_rows):
                name_index = max(
                    range(max(len(row) for row in data_rows)),
                    key=lambda index: sum(index < len(row) and _looks_like_person_name(row[index]) for row in data_rows),
                )
            if not any(id_index < len(row) and row[id_index] is not None for row in data_rows):
                id_candidates = [index for index in range(max(len(row) for row in data_rows)) if index != name_index]
                id_index = max(
                    id_candidates,
                    key=lambda index: sum(index < len(row) and _looks_like_matricule(row[index]) for row in data_rows),
                )
            if not any(matricule_index < len(row) and _looks_like_matricule(row[matricule_index]) for row in data_rows):
                matricule_candidates = [
                    index for index in range(max(len(row) for row in data_rows))
                    if index not in {name_index, id_index}
                ]
                matricule_index = max(
                    matricule_candidates,
                    key=lambda index: (
                        sum(index < len(row) and _looks_like_matricule(row[index]) for row in data_rows),
                        index > name_index,
                        index,
                    ),
                )
        for row_number, row in enumerate(rows[1:], start=2):
            name = str(row[name_index] or "").strip() if name_index < len(row) else ""
            normalized = normalized_source_name(name)
            if not normalized:
                continue
            candidates[normalized].append({
                "name": name,
                "external_id": str(row[id_index]).strip() if id_index < len(row) and row[id_index] is not None else None,
                "matricule": _clean_matricule(row[matricule_index] if matricule_index < len(row) else None),
                "sheet": sheet.title,
                "row": row_number,
            })
    return candidates


def reconcile_agent_matricules(
    db: Session,
    source_path: Path | None = None,
    *,
    agent_ids: set[int] | None = None,
) -> dict:
    path = source_path or resolve_configured_path(get_settings().agent_matricule_path)
    if not path.is_file() or not path.stat().st_size:
        raise FileNotFoundError(f"Référentiel matricules introuvable ou vide : {path}")
    candidates = _excel_candidates(path)
    agents_query = select(Agent).order_by(Agent.id)
    if agent_ids is not None:
        agents_query = agents_query.where(Agent.id.in_(agent_ids)) if agent_ids else agents_query.where(False)
    agents = db.scalars(agents_query).all()
    agencies = {agency.id: agency.name for agency in db.scalars(select(Agency)).all()}
    matched = pending = ambiguous = 0
    unknown = []
    anomalies = []
    matched_source_names = set()
    for agent in agents:
        key = normalized_source_name(agent.name)
        rows = candidates.get(key, [])
        matched_source_names.add(key)
        distinct_matricules = sorted({row["matricule"] for row in rows if row["matricule"]})
        if len(distinct_matricules) == 1:
            status = "MATCHED"
            matricule = distinct_matricules[0]
            matched += 1
            matching_rows = [row for row in rows if row["matricule"] == matricule]
            source = matching_rows[0]
            anomaly = None
            if len(matching_rows) > 1:
                anomaly = f"Doublon source : {len(matching_rows)} lignes concordantes"
                anomalies.append({"agent_id": agent.id, "agent_name": agent.name, "message": anomaly})
        elif len(distinct_matricules) > 1:
            status = "AMBIGUOUS"
            matricule = None
            pending += 1
            ambiguous += 1
            source = rows[0] if rows else {}
            anomaly = f"Matricules contradictoires : {', '.join(distinct_matricules)}"
            anomalies.append({"agent_id": agent.id, "agent_name": agent.name, "message": anomaly})
        else:
            status = "MISSING"
            matricule = None
            pending += 1
            source = rows[0] if rows else {}
            anomaly = "Aucune matricule valide dans le référentiel" if rows else "GP absent du référentiel"
            anomalies.append({"agent_id": agent.id, "agent_name": agent.name, "message": anomaly})
        mapping = db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == agent.id))
        if mapping is None:
            mapping = AgentMatricule(agent_id=agent.id)
            db.add(mapping)
        mapping.agent_name = agent.name
        mapping.normalized_name = key
        mapping.external_id = source.get("external_id")
        mapping.matricule = matricule
        mapping.status = status
        mapping.source_sheet = source.get("sheet")
        mapping.source_row = source.get("row")
        mapping.anomaly = anomaly
    for key, rows in candidates.items():
        if key not in matched_source_names:
            unknown.append({"normalized_name": key, "source_names": sorted({r["name"] for r in rows})})
    return {
        "source_path": str(path),
        "agents_total": len(agents),
        "matched": matched,
        "pending": pending,
        "ambiguous": ambiguous,
        "unknown_source_names": unknown,
        "anomalies": anomalies,
        "agency_names": agencies,
    }


def _agent_context(db: Session, action: PlanningAction) -> tuple[Agent | None, Agency | None]:
    agency = db.scalar(select(Agency).where(Agency.name == action.agency_name))
    if agency is None:
        return None, None
    candidates = [agent for agent in db.scalars(select(Agent).where(Agent.agency_id == agency.id)).all()
                  if normalized_agent_name_key(agent.name) == normalized_agent_name_key(action.agent_name)]
    return (candidates[0], agency) if len(candidates) == 1 else (None, agency)


def _existing_draft(
    db: Session,
    *,
    agent: Agent | None,
    agency: Agency,
    gp_name: str,
    week_start: date,
) -> MissionOrder | None:
    query = select(MissionOrder).where(
        MissionOrder.agency_id == agency.id,
        MissionOrder.status == "DRAFT",
        MissionOrder.week_start == week_start,
    )
    if agent is not None:
        query = query.where(MissionOrder.agent_id == agent.id)
    else:
        query = query.where(MissionOrder.agent_id.is_(None), MissionOrder.normalized_gp_name == normalized_agent_name_key(gp_name))
    return db.scalar(query.order_by(MissionOrder.id.asc()).limit(1))


def ensure_mission_order_line(db: Session, action: PlanningAction) -> tuple[MissionOrder, MissionOrderLine, bool]:
    existing = db.scalar(select(MissionOrderLine).where(MissionOrderLine.planning_action_id == action.id))
    agent, agency = _agent_context(db, action)
    if agency is None:
        raise ValueError("Agence du GP introuvable : la ligne d'ordre de mission ne peut pas être rattachée")
    location = mission_location(
        db,
        action.action_type,
        action.governorate_code,
        action.delegation_code,
        action.client_phone,
        action.visit_reason,
    )
    reason = validate_visit_reason(action.action_type, action.visit_reason)
    address = str(action.travel_address or "").strip() or (location[0] if location else "")
    action.travel_address = address
    week_start = week_start_for(action.action_date)
    previous_order = db.get(MissionOrder, existing.mission_order_id) if existing is not None else None
    order = previous_order if previous_order is not None and previous_order.status == "DRAFT" and previous_order.week_start == week_start else None
    if order is None:
        order = _existing_draft(
            db,
            agent=agent,
            agency=agency,
            gp_name=action.agent_name,
            week_start=week_start,
        )
    if order is None:
        order = MissionOrder(
            agent_id=agent.id if agent else None,
            agency_id=agency.id,
            gp_name=agent.name if agent else action.agent_name,
            normalized_gp_name=normalized_agent_name_key(agent.name if agent else action.agent_name),
            agency_name=agency.name,
            week_start=week_start,
        )
        db.add(order)
        db.flush()
    line_client_name = action.client_name
    if existing is not None:
        existing.mission_order_id = order.id
        existing.travel_date = action.action_date
        existing.client_name = line_client_name
        existing.travel_address = address
        existing.governorate_code = action.governorate_code
        existing.delegation_code = action.delegation_code
        existing.client_phone = action.client_phone
        existing.visit_reason = reason or ""
        existing.action_type = action.action_type
        existing.visit_type = action.visit_type
        existing.status = "ACTIVE" if action.status != "CANCELLED" else "CANCELLED"
        for affected_order in {candidate.id: candidate for candidate in (previous_order, order) if candidate is not None}.values():
            if affected_order.status == "DRAFT":
                affected_order.generated_file_path = None
                affected_order.generated_at = None
        db.flush()
        return order, existing, False
    line = MissionOrderLine(
        mission_order_id=order.id,
        planning_action_id=action.id,
        travel_date=action.action_date,
        client_name=line_client_name,
        travel_address=address,
        governorate_code=action.governorate_code,
        delegation_code=action.delegation_code,
        client_phone=action.client_phone,
        visit_reason=reason or "",
        action_type=action.action_type,
        visit_type=action.visit_type,
        status="ACTIVE" if action.status != "CANCELLED" else "CANCELLED",
    )
    db.add(line)
    if order.status == "DRAFT":
        order.generated_file_path = None
        order.generated_at = None
    db.flush()
    return order, line, True


def get_matricule(db: Session, agent_id: int | None) -> AgentMatricule | None:
    if agent_id is None:
        return None
    return db.scalar(select(AgentMatricule).where(AgentMatricule.agent_id == agent_id))


def order_completeness(db: Session, order: MissionOrder, lines: list[MissionOrderLine] | None = None) -> tuple[bool, list[str], AgentMatricule | None]:
    mapping = get_matricule(db, order.agent_id)
    missing = []
    if not order.gp_name:
        missing.append("GP")
    if not order.agency_name:
        missing.append("Agence")
    if mapping is None or mapping.status != "MATCHED" or not mapping.matricule:
        missing.append("Matricule GP")
    lines = lines if lines is not None else db.scalars(select(MissionOrderLine).where(MissionOrderLine.mission_order_id == order.id, MissionOrderLine.status == "ACTIVE").order_by(MissionOrderLine.travel_date, MissionOrderLine.id)).all()
    if not lines:
        missing.append("Déplacement")
    for index, line in enumerate(lines, 1):
        action = db.get(PlanningAction, line.planning_action_id)
        if not line.travel_date:
            missing.append(f"Date déplacement {index}")
        if not line.travel_address:
            missing.append(f"Adresse déplacement {index}")
        if not line.governorate_code or not line.delegation_code:
            missing.append(f"Gouvernorat/délégation {index}")
        else:
            try:
                governorate, delegation = resolve_location(db, line.governorate_code, line.delegation_code)
                # ``travel_address`` is the actual place visited.  It is not
                # expected to equal the administrative label; requiring that
                # equality incorrectly marked valid detailed addresses as
                # incomplete.
            except ValueError:
                missing.append(f"Gouvernorat/délégation invalide {index}")
        is_prospect_visit = action is not None and (
            action.visit_type in {"PROSPECTION", "EVALUATION"}
            or action.visit_reason in {"Prospection", "Évaluation"}
        )
        if not is_prospect_visit and (
            not line.client_phone or not re.fullmatch(r"\d{8}", str(line.client_phone))
        ):
            missing.append(f"Téléphone client {index}")
        if not line.visit_reason:
            missing.append(f"Motif visite {index}")
    return not missing, missing, mapping


def _set_cell_text(cell, value: str) -> None:
    nodes = cell._tc.xpath(".//w:t")
    if nodes:
        nodes[0].text = value
        for node in nodes[1:]:
            node.text = ""
        return
    paragraph = cell.paragraphs[0]._p
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    text.text = value
    run.append(text)
    paragraph.append(run)


def _replace_paragraph_markers(paragraph, replacements: dict[str, str]) -> None:
    nodes = paragraph._p.xpath(".//w:t")
    if not nodes:
        return
    for marker, replacement in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
        while True:
            current = "".join(node.text or "" for node in nodes)
            start = current.find(marker)
            if start < 0:
                break
            end = start + len(marker)
            offsets = []
            cursor = 0
            for node in nodes:
                value = node.text or ""
                offsets.append((cursor, cursor + len(value)))
                cursor += len(value)
            start_node = next(i for i, (left, right) in enumerate(offsets) if left <= start < right or (start == right and start == end))
            end_node = next(i for i, (left, right) in enumerate(offsets) if left < end <= right)
            start_left, _ = offsets[start_node]
            _, end_right = offsets[end_node]
            if start_node == end_node:
                value = nodes[start_node].text or ""
                local = start - start_left
                nodes[start_node].text = value[:local] + replacement + value[local + len(marker):]
            else:
                start_value = nodes[start_node].text or ""
                end_value = nodes[end_node].text or ""
                nodes[start_node].text = start_value[:start - start_left] + replacement
                for node in nodes[start_node + 1:end_node]:
                    node.text = ""
                nodes[end_node].text = end_value[end - offsets[end_node][0]:]


def _structured_line_address(db: Session, line: MissionOrderLine | None) -> str:
    """Build the client address from the actual address and validated geography."""
    if line is None:
        return ""
    governorate = db.get(ReferenceGovernorate, line.governorate_code) if line.governorate_code else None
    delegation = db.get(ReferenceDelegation, line.delegation_code) if line.delegation_code else None
    parts = []
    if str(line.travel_address or "").strip():
        parts.append(f"Adresse : {str(line.travel_address).strip()}")
    if delegation is not None:
        parts.append(f"Délégation : {str(delegation.label).strip()}")
    if governorate is not None:
        parts.append(f"Gouvernorat : {str(governorate.label).strip()}")
    return "\n".join(parts)


def _line_replacements(db: Session, index: int, line: MissionOrderLine | None) -> dict[str, str]:
    purpose = ""
    if line:
        purpose = line.visit_reason or ""
        if line.action_type or line.visit_type:
            purpose = "\n".join(part for part in (
                f"Motif : {line.action_type}" if line.action_type else None,
                f"Type de visite : {line.visit_type}" if line.visit_type else None,
            ) if part)
    return {
        f"«Date_déplacement_{index}»": line.travel_date.strftime("%d/%m/%Y") if line and line.travel_date else "",
        f"«Nom_client_{index}»": line.client_name or "" if line else "",
        f"«Adresse_{index}»": _structured_line_address(db, line),
        f"«Objet_{index}»": purpose,
    }


def _field_char_type(element) -> str | None:
    field_chars = element.xpath(".//w:fldChar", namespaces=WORD_NAMESPACES)
    return field_chars[0].get(qn("w:fldCharType")) if field_chars else None


def _flatten_merge_fields(document_xml: bytes) -> bytes:
    """Replace MERGEFIELD containers with their already-materialized display text."""
    parser = etree.XMLParser(remove_blank_text=False)
    root = etree.fromstring(document_xml, parser)

    for field in root.xpath(".//w:fldSimple", namespaces=WORD_NAMESPACES):
        if "MERGEFIELD" not in str(field.get(qn("w:instr"), "")).upper():
            continue
        parent = field.getparent()
        position = parent.index(field)
        for child in list(field):
            parent.insert(position, child)
            position += 1
        parent.remove(field)

    for paragraph in root.xpath(".//w:p", namespaces=WORD_NAMESPACES):
        children = list(paragraph)
        index = 0
        while index < len(children):
            if _field_char_type(children[index]) != "begin":
                index += 1
                continue
            depth = 1
            separator_index = None
            instruction_parts: list[str] = []
            end_index = None
            cursor = index + 1
            while cursor < len(children):
                child = children[cursor]
                instruction_parts.extend(child.xpath(".//w:instrText/text()", namespaces=WORD_NAMESPACES))
                field_type = _field_char_type(child)
                if field_type == "begin":
                    depth += 1
                elif field_type == "separate" and depth == 1 and separator_index is None:
                    separator_index = cursor
                elif field_type == "end":
                    depth -= 1
                    if depth == 0:
                        end_index = cursor
                        break
                cursor += 1
            if end_index is None:
                break
            if separator_index is not None and "MERGEFIELD" in "".join(instruction_parts).upper():
                for child in children[index:separator_index + 1]:
                    paragraph.remove(child)
                paragraph.remove(children[end_index])
                children = list(paragraph)
                continue
            index = end_index + 1

    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")


def make_mission_order_document_standalone(data: bytes) -> bytes:
    """Remove legacy mail-merge fields and external Excel/SQL connections from a DOCX."""
    output = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(output, "w", compression=ZIP_DEFLATED) as target:
        for item in source.infolist():
            payload = source.read(item.filename)
            if item.filename == "word/document.xml":
                payload = _flatten_merge_fields(payload)
            elif item.filename == "word/settings.xml":
                parser = etree.XMLParser(remove_blank_text=False)
                root = etree.fromstring(payload, parser)
                for mail_merge in root.xpath("./w:mailMerge", namespaces=WORD_NAMESPACES):
                    root.remove(mail_merge)
                payload = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
            elif item.filename == "word/_rels/settings.xml.rels":
                parser = etree.XMLParser(remove_blank_text=False)
                root = etree.fromstring(payload, parser)
                for relationship in list(root):
                    if relationship.get("Type") == MAIL_MERGE_RELATIONSHIP_TYPE:
                        root.remove(relationship)
                payload = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone="yes")
            target.writestr(item, payload)
    return output.getvalue()


def generate_mission_order_document(db: Session, order: MissionOrder) -> tuple[bytes, str, str]:
    week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == order.week_start))
    week_end = week.week_end if week is not None else order.week_start + timedelta(days=6)
    lines = db.scalars(
        select(MissionOrderLine).where(
            MissionOrderLine.mission_order_id == order.id,
            MissionOrderLine.status == "ACTIVE",
            MissionOrderLine.travel_date >= order.week_start,
            MissionOrderLine.travel_date <= week_end,
        ).order_by(MissionOrderLine.travel_date, MissionOrderLine.id)
    ).all()
    complete, missing, mapping = order_completeness(db, order, lines)
    if not complete:
        raise ValueError("Données obligatoires manquantes : " + ", ".join(missing))
    path = template_path()
    if not path.is_file() or not path.stat().st_size:
        raise FileNotFoundError(f"Modèle Word introuvable ou vide : {path}")
    template_bytes = path.read_bytes()
    template_checksum = sha256(template_bytes).hexdigest()
    document = Document(BytesIO(template_bytes))
    if len(document.tables) < 3 or len(document.tables[1].rows) < 26:
        raise ValueError("Structure du modèle Word incompatible : tableau des déplacements incomplet")
    header = document.tables[0]
    for cell, marker, value in (
        (header.cell(2, 1), "«Agence»", order.agency_name),
        (header.cell(2, 3), "«Nom_du_GP»", order.gp_name),
        (header.cell(2, 5), "«Matricule_GP»", mapping.matricule),
    ):
        for paragraph in cell.paragraphs:
            _replace_paragraph_markers(paragraph, {marker: value})
    table = document.tables[1]
    template_row = deepcopy(table.rows[25]._tr)
    for extra_index in range(max(0, len(lines) - 25)):
        table._tbl.insert(26 + extra_index, deepcopy(template_row))
    for table_index, table_item in enumerate(document.tables):
        for row_index, row in enumerate(table_item.rows):
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    if table_index == 1 and row_index > 0:
                        source_index = min(row_index, 25)
                        if row_index <= len(lines):
                            replacements = _line_replacements(db, source_index, lines[row_index - 1])
                        elif row_index <= 25:
                            replacements = {key: "" for key in _line_replacements(db, source_index, None).keys()}
                        else:
                            replacements = {}
                        _replace_paragraph_markers(paragraph, replacements)
    fallback_replacements = {key: "" for key in _line_replacements(db, 1, None).keys()}
    for source_index, line in enumerate(lines[:25], 1):
        fallback_replacements.update(_line_replacements(db, source_index, line))
    for row in document.tables[1].rows:
        for cell in row.cells:
            for paragraph in cell.paragraphs:
                _replace_paragraph_markers(paragraph, fallback_replacements)
    buffer = BytesIO()
    document.save(buffer)
    data = make_mission_order_document_standalone(buffer.getvalue())
    rendered_document = Document(BytesIO(data))
    rendered_text = "".join(cell.text for table_item in rendered_document.tables for row in table_item.rows for cell in row.cells)
    with ZipFile(BytesIO(data)) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
        settings_xml = archive.read("word/settings.xml").decode("utf-8")
        settings_relationships = (
            archive.read("word/_rels/settings.xml.rels").decode("utf-8")
            if "word/_rels/settings.xml.rels" in archive.namelist()
            else ""
        )
    if "«" in rendered_text or "Date_déplacement_" in rendered_text or "«" in document_xml:
        leftovers = [cell.text for table_item in rendered_document.tables for row in table_item.rows for cell in row.cells if "«" in cell.text or "Date_déplacement_" in cell.text]
        raise ValueError("Le document généré contient encore des marqueurs : " + repr(leftovers[:8]))
    forbidden_ooxml = ("mailMerge", "MERGEFIELD", "Feuil1$", "Microsoft.ACE.OLEDB", ".xlsx")
    package_xml = document_xml + settings_xml + settings_relationships
    if any(token.lower() in package_xml.lower() for token in forbidden_ooxml):
        raise ValueError("Le document généré contient encore une liaison de publipostage externe")
    return data, template_checksum, mapping.matricule


def persist_generated_document(db: Session, order: MissionOrder) -> Path:
    data, checksum, _ = generate_mission_order_document(db, order)
    directory = storage_dir()
    directory.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{order.agency_name}_{order.gp_name}").strip("._") or "ordre_mission"
    week = db.scalar(select(PlanningWeek).where(PlanningWeek.week_start == order.week_start))
    week_end = week.week_end if week is not None else order.week_start + timedelta(days=6)
    filename = f"Ordres_Mission_Semaine_{order.week_start}_{week_end}_{safe}_v{order.version}.docx"
    target = directory / filename
    target.write_bytes(data)
    order.generated_file_path = str(target)
    order.generated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    order.template_checksum = checksum
    db.flush()
    return target


def mapping_report(db: Session, *, agent_ids: set[int] | None = None) -> dict:
    query = select(AgentMatricule).order_by(AgentMatricule.agent_name)
    if agent_ids is not None:
        query = query.where(AgentMatricule.agent_id.in_(agent_ids)) if agent_ids else query.where(False)
    rows = db.scalars(query).all()
    return {
        "total": len(rows),
        "matched": sum(row.status == "MATCHED" for row in rows),
        "pending": sum(row.status != "MATCHED" for row in rows),
        "anomalies": [
            {"id": row.id, "agent_id": row.agent_id, "agent_name": row.agent_name, "status": row.status, "matricule": row.matricule, "anomaly": row.anomaly}
            for row in rows if row.status != "MATCHED" or row.anomaly
        ],
        "items": [
            {"id": row.id, "agent_id": row.agent_id, "agent_name": row.agent_name, "status": row.status, "matricule": row.matricule, "anomaly": row.anomaly}
            for row in rows
        ],
    }
