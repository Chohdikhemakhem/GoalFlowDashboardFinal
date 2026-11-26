from __future__ import annotations

from datetime import datetime, timezone
from difflib import SequenceMatcher
from io import BytesIO
import re
import unicodedata

from fastapi import HTTPException, status
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import Agency, Agent, GpDirectoryAgencyMapping, GpDirectoryEntry, GpDirectoryImport, User
from app.models.planning_entities import AgentMatricule
from app.services.agent_identity import normalized_agent_name_key

MAX_GP_DIRECTORY_BYTES = 10 * 1024 * 1024
GP_POSITION_KEYS = frozenset({"GPMICRO", "GPMICROPARINTERIM", "GPMOBILE", "GPTPME"})
REQUIRED_HEADERS = ("Mat", "Prénom", "Nom", "nomcomplet", "E-mail", "Etab", "Manager", "Poste")


def _key(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).replace("\xa0", " ")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^A-Za-z0-9]+", "", text).upper()


def _display(value: object) -> str | None:
    text = re.sub(r"\s+", " ", str(value or "").replace("\xa0", " ").strip())
    return text or None


def _agency_key(value: object) -> str:
    return _key(value)


def _agency_alias_key(value: object) -> str:
    key = _agency_key(value)
    if key.startswith("AGENCE"):
        key = key[6:]
    if key.startswith("EL") and len(key) > 4:
        key = key[2:]
    return key


def _agency_candidates(source_name: str | None, agencies: dict[str, Agency]) -> list[dict]:
    source_key = _agency_alias_key(source_name)
    scored = []
    seen_agency_ids: set[int] = set()
    for agency in agencies.values():
        if agency.id in seen_agency_ids:
            continue
        seen_agency_ids.add(agency.id)
        target_key = _agency_alias_key(agency.name)
        score = SequenceMatcher(None, source_key, target_key).ratio()
        # Keep the best existing-agency candidates even when the label is very
        # different (for example CENTREVILLE vs TCV).  A low score must never
        # auto-map; it is only exposed for an explicit SUPER_ADMIN choice.
        scored.append((score, {"agency_id": agency.id, "agency_name": agency.name, "score": round(score, 3)}))
    return [item for _, item in sorted(scored, key=lambda value: (-value[0], value[1]["agency_name"]))[:5]]


def _headers(sheet) -> dict[str, int]:
    rows = list(sheet.iter_rows(min_row=1, max_row=min(5, sheet.max_row), values_only=True))
    for values in rows:
        found = {_key(value): index for index, value in enumerate(values) if value is not None}
        required_keys = {_key(item) for item in REQUIRED_HEADERS}
        if required_keys.issubset(found):
            return found
    raise ValueError("La feuille Sheet1 doit contenir les colonnes Mat, Prénom, Nom, nomcomplet, E-mail, Etab, Manager et Poste.")


def _read_rows(content: bytes, filename: str) -> tuple[str, list[dict], int, int]:
    if not content or len(content) > MAX_GP_DIRECTORY_BYTES:
        raise ValueError("Le fichier est vide ou dépasse 10 Mo.")
    if not filename.lower().endswith(".xlsx"):
        raise ValueError("Format non autorisé : utilisez un fichier Excel .xlsx.")
    try:
        workbook = load_workbook(BytesIO(content), read_only=True, data_only=True, keep_vba=False)
        if "Sheet1" not in workbook.sheetnames:
            raise ValueError("La feuille obligatoire Sheet1 est absente.")
        sheet = workbook["Sheet1"]
        columns = _headers(sheet)
        rows = []
        total_rows = 0
        ignored_non_gp = 0
        for row_number, values in enumerate(sheet.iter_rows(min_row=2, values_only=True), start=2):
            if not any(value not in (None, "") for value in values):
                continue
            total_rows += 1
            def value_for(header: str):
                index = columns.get(_key(header))
                return values[index] if index is not None and index < len(values) else None
            position = _display(value_for("Poste"))
            position_key = _key(position)
            if position_key not in GP_POSITION_KEYS:
                ignored_non_gp += 1
                continue
            full_name = _display(value_for("nomcomplet")) or ""
            rows.append({
                "source_row": row_number,
                "matricule": _display(value_for("Mat")),
                "first_name": _display(value_for("Prénom")),
                "last_name": _display(value_for("Nom")),
                "full_name": full_name,
                "email": _display(value_for("E-mail")),
                "agency_name": _display(value_for("Etab")),
                "manager": _display(value_for("Manager")),
                "position": position,
                "source_status": _display(value_for("Statut")),
                "raw_data": {"Mat": _display(value_for("Mat")), "Prénom": _display(value_for("Prénom")), "Nom": _display(value_for("Nom")), "nomcomplet": full_name, "E-mail": _display(value_for("E-mail")), "Etab": _display(value_for("Etab")), "Manager": _display(value_for("Manager")), "Poste": position, "Statut": _display(value_for("Statut"))},
            })
        return sheet.title, rows, total_rows, ignored_non_gp
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Le fichier Excel est illisible ou corrompu.") from exc


def _existing_indexes(db: Session):
    agency_rows = db.scalars(select(Agency)).all()
    agencies = { _agency_key(a.name): a for a in agency_rows }
    for agency in agency_rows:
        agencies.setdefault(_agency_alias_key(agency.name), agency)
    for mapping in db.scalars(select(GpDirectoryAgencyMapping)).all():
        agency = db.get(Agency, mapping.agency_id)
        if agency:
            agencies.setdefault(mapping.source_key, agency)
    mappings = db.scalars(select(AgentMatricule).where(AgentMatricule.agent_id.is_not(None))).all()
    all_agents = db.scalars(select(Agent)).all()
    agents = list(all_agents)
    by_matricule = {}
    for mapping in mappings:
        if mapping.matricule:
            bucket = by_matricule.setdefault(_key(mapping.matricule), [])
            if not any(existing.agent_id == mapping.agent_id for existing in bucket):
                bucket.append(mapping)
    by_name_agency = {}
    for agent in agents:
        by_name_agency.setdefault((normalized_agent_name_key(agent.name), agent.agency_id), []).append(agent)
    users_by_agent = {}
    for user in db.scalars(select(User).where(User.agent_id.is_not(None))).all():
        users_by_agent.setdefault(user.agent_id, []).append(user)
    matricules_by_agent = {}
    for mapping in mappings:
        if mapping.agent_id:
            matricules_by_agent.setdefault(mapping.agent_id, []).append(mapping.matricule)
    return agencies, by_matricule, by_name_agency, {agent.id: agent for agent in all_agents}, users_by_agent, matricules_by_agent


def build_gp_directory_preview(db: Session, content: bytes, filename: str, agency_mappings: dict[str, int] | None = None) -> dict:
    sheet_name, rows, total_rows, ignored_non_gp = _read_rows(content, filename)
    agencies, by_matricule, by_name_agency, agents_by_id, users_by_agent, matricules_by_agent = _existing_indexes(db)
    file_matricules: dict[str, int] = {}
    for row in rows:
        if row["matricule"]:
            key = _key(row["matricule"])
            file_matricules[key] = file_matricules.get(key, 0) + 1
    preview_rows = []
    agency_candidates: dict[str, list[dict]] = {}
    resolved_mappings = dict(agency_mappings or {})
    anomalies: list[str] = []
    counters = {"new_count": 0, "matched_count": 0, "changed_count": 0, "duplicate_count": 0, "invalid_count": 0, "ambiguous_count": 0, "missing_matricule_count": 0}
    for row in rows:
        status_value = "NEW"
        decision = "NEW"
        anomaly = None
        agent_id = None
        matricule_key = _key(row["matricule"])
        matching_agents = []
        source_key = _agency_alias_key(row["agency_name"])
        agency = agencies.get(_agency_key(row["agency_name"])) or agencies.get(source_key)
        if agency is not None and source_key:
            # Keep the resolved alias in the preview so the UI can submit it
            # again and subsequent imports reuse the same decision.
            resolved_mappings.setdefault(source_key, agency.id)
        if agency is None and source_key in resolved_mappings:
            agency = db.get(Agency, int(resolved_mappings[source_key]))
        if agency is None:
            candidates = _agency_candidates(row["agency_name"], agencies)
            agency_candidates.setdefault(source_key, candidates)
            # A fuzzy score is only evidence for the SUPER_ADMIN selector;
            # it is never an implicit assignment.  This is important for
            # labels such as EZZAHROUNI/EZAHROUNI where a one-character
            # variation must still be confirmed against the official agency.
        matches = []
        if not row["full_name"] or not row["agency_name"]:
            status_value = "INVALID"; anomaly = "Nom complet et agence obligatoires."; counters["invalid_count"] += 1
        elif not agency:
            status_value = "UNKNOWN_AGENCY"; anomaly = "Agence absente du référentiel applicatif : sélection SUPER_ADMIN requise."; counters["invalid_count"] += 1
        elif matricule_key and file_matricules.get(matricule_key, 0) > 1:
            status_value = "DUPLICATE_MATRICULE"; anomaly = "Matricule dupliqué dans le fichier."; counters["duplicate_count"] += 1
        elif matricule_key and by_matricule.get(matricule_key):
            matches = by_matricule[matricule_key]
            agent_id = matches[0].agent_id
            matching_agents = [{"agent_id": item.agent_id, "agent_name": agents_by_id.get(item.agent_id).name if agents_by_id.get(item.agent_id) else item.agent_name, "agency_id": agents_by_id.get(item.agent_id).agency_id if agents_by_id.get(item.agent_id) else None, "agency_name": next((a.name for a in agencies.values() if agents_by_id.get(item.agent_id) and a.id == agents_by_id[item.agent_id].agency_id), None), "is_active": bool(agents_by_id.get(item.agent_id) and agents_by_id[item.agent_id].is_active), "users": [{"user_id": user.id, "email": user.email, "is_active": bool(user.is_active)} for user in users_by_agent.get(item.agent_id, [])]} for item in matches]
            status_value = "MULTIPLE_MATCHES" if len(matches) > 1 else "MATCHED"
            decision = "UPDATE_ALL_MATCHES" if len(matches) > 1 else "UPDATE"
            counters["matched_count"] += 1
        else:
            matches = by_name_agency.get((normalized_agent_name_key(row["full_name"]), agency.id), [])
            if len(matches) > 1:
                status_value = "AMBIGUOUS"; decision = "MANUAL_REVIEW"; anomaly = "Plusieurs fiches correspondent au nom et à l'agence."; counters["ambiguous_count"] += 1
            elif len(matches) == 1:
                agent_id = matches[0].id
                current_matricules = {_key(value) for value in matricules_by_agent.get(agent_id, []) if value}
                if matricule_key and current_matricules and matricule_key not in current_matricules:
                    status_value = "MANUAL_REVIEW"; decision = "MANUAL_REVIEW"; anomaly = "Le matricule importé diffère du matricule déjà rattaché à cette fiche."; counters["ambiguous_count"] += 1
                else:
                    status_value = "MATCHED_WITHOUT_MATRICULE"; decision = "UPDATE"; counters["matched_count"] += 1
            elif not row["matricule"]:
                status_value = "MISSING_MATRICULE"; anomaly = "Nouveau GP sans matricule : correspondance impossible de façon certaine."; counters["missing_matricule_count"] += 1
            else:
                counters["new_count"] += 1
        if decision in {"UPDATE", "UPDATE_ALL_MATCHES"} and agency:
            target_ids = {item["agent_id"] for item in matching_agents} or ({agent_id} if agent_id else set())
            conflicting = [agent for agent in agents_by_id.values() if agent.id not in target_ids and agent.agency_id == agency.id and normalized_agent_name_key(agent.name) == normalized_agent_name_key(row["full_name"])]
            if decision == "UPDATE_ALL_MATCHES" and len({item["agency_id"] for item in matching_agents}) == 1:
                conflicting.extend(item for item in matching_agents if normalized_agent_name_key(item["agent_name"]) != normalized_agent_name_key(row["full_name"]))
            if conflicting:
                decision = "MANUAL_REVIEW"; status_value = "MANUAL_REVIEW"; anomaly = "La mise à jour créerait un conflit d'unicité (nom, agence)."; counters["ambiguous_count"] += 1
        if not matching_agents and matches and status_value != "MULTIPLE_MATCHES":
            matching_agents = [{"agent_id": item.id, "agent_name": item.name, "agency_id": item.agency_id, "agency_name": next((a.name for a in agencies.values() if a.id == item.agency_id), None), "is_active": item.is_active, "users": [{"user_id": user.id, "email": user.email, "is_active": bool(user.is_active)} for user in users_by_agent.get(item.id, [])]} for item in matches]
        if status_value in {"UNKNOWN_AGENCY", "DUPLICATE_MATRICULE", "AMBIGUOUS", "MANUAL_REVIEW", "AGENCY_CHANGE_REVIEW", "INACTIVE_AGENT_REVIEW", "MISSING_MATRICULE", "INVALID"}:
            anomalies.append(f"Ligne {row['source_row']}: {anomaly}")
        current_values = [{"agent_id": item["agent_id"], "name": item["agent_name"], "agency_id": item["agency_id"], "is_active": item["is_active"], "matricules": matricules_by_agent.get(item["agent_id"], [])} for item in matching_agents]
        preserve_multi_agency = decision == "UPDATE_ALL_MATCHES" and len({item["agency_id"] for item in matching_agents}) > 1
        matched_statuses = {bool(item["is_active"]) for item in matching_agents}
        planned_status = next(iter(matched_statuses)) if len(matched_statuses) == 1 else None
        planned_values = {"name": row["full_name"], "agency_id": None if preserve_multi_agency else (agency.id if agency else None), "agency_name": "Conservée pour chaque fiche" if preserve_multi_agency else (agency.name if agency else None), "is_active": True if decision == "NEW" else planned_status, "status_policy": "NEW_ACTIVE" if decision == "NEW" else "PRESERVE_EXISTING", "matricule": row["matricule"]}
        preview_rows.append({**{key: row[key] for key in ("source_row", "matricule", "first_name", "last_name", "full_name", "email", "agency_name", "manager", "position", "source_status")}, "agent_id": agent_id, "matched_agent_ids": [item["agent_id"] for item in matching_agents], "matching_agents": matching_agents, "agency_id": agency.id if agency else None, "agency_candidates": agency_candidates.get(source_key, []), "match_status": status_value, "decision": decision, "current_values": current_values, "planned_values": planned_values, "anomaly": anomaly})
    blocking = len(anomalies)
    return {"file_name": filename, "sheet_name": sheet_name, "total_rows": total_rows, "gp_count": len(rows), "ignored_non_gp_count": ignored_non_gp, **counters, "blocking_anomaly_count": blocking, "can_confirm": blocking == 0, "rows": preview_rows, "anomalies": anomalies, "agency_candidates": agency_candidates, "agency_mappings": resolved_mappings}


def confirm_gp_directory_import(db: Session, actor, content: bytes, filename: str, agency_mappings: dict[str, int] | None = None) -> dict:
    preview = build_gp_directory_preview(db, content, filename, agency_mappings)
    if not preview["can_confirm"]:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail={"code": "gp_directory_blocking_anomalies", "message": "Corrigez les anomalies bloquantes dans l'aperçu avant confirmation.", "preview": preview})
    _, rows, _, _ = _read_rows(content, filename)
    agencies, by_matricule, by_name_agency, existing_agents, _users_by_agent, _matricules_by_agent = _existing_indexes(db)
    matched_ids: set[int] = set()
    activated_count = 0
    source_names = {}
    for row in rows:
        source_names.setdefault(_agency_alias_key(row["agency_name"]), row["agency_name"])
    audit = GpDirectoryImport(file_name=filename, imported_by_user_id=actor.id, status="CONFIRMED", total_rows=preview["total_rows"], gp_count=preview["gp_count"], ignored_non_gp_count=preview["ignored_non_gp_count"], new_count=preview["new_count"], matched_count=preview["matched_count"], changed_count=preview["changed_count"], duplicate_count=preview["duplicate_count"], invalid_count=preview["invalid_count"], ambiguous_count=preview["ambiguous_count"], missing_matricule_count=preview["missing_matricule_count"], errors_json=preview["anomalies"])
    db.add(audit); db.flush()
    for source_key, agency_id in preview.get("agency_mappings", {}).items():
        agency = db.get(Agency, int(agency_id))
        if agency is None:
            raise HTTPException(status_code=422, detail={"code": "invalid_agency_mapping", "message": f"Agence sélectionnée introuvable pour {source_key}."})
        existing_mapping = db.scalar(select(GpDirectoryAgencyMapping).where(GpDirectoryAgencyMapping.source_key == source_key))
        if existing_mapping is None:
            db.add(GpDirectoryAgencyMapping(source_key=source_key, source_name=source_names.get(source_key) or source_key, agency_id=agency.id, created_by_user_id=actor.id))
        else:
            existing_mapping.source_name = source_names.get(source_key) or existing_mapping.source_name
            existing_mapping.agency_id = agency.id; existing_mapping.created_by_user_id = actor.id
    preview_rows_by_source = {item["source_row"]: item for item in preview["rows"]}
    for row in rows:
        source_key = _agency_alias_key(row["agency_name"])
        preview_row = preview_rows_by_source[row["source_row"]]
        decision = preview_row["decision"]
        agency_id = preview_row.get("agency_id")
        agency = db.get(Agency, agency_id) if agency_id else None
        target_ids = [int(agent_id) for agent_id in preview_row.get("matched_agent_ids", []) if agent_id]
        matched_agents = [db.get(Agent, agent_id) for agent_id in target_ids]
        matched_agents = [item for item in matched_agents if item is not None]
        agent = matched_agents[0] if matched_agents else None
        was_new = decision == "NEW"

        if decision in {"UPDATE", "UPDATE_ALL_MATCHES"} and matched_agents:
            # The preview has already established the exact target identities.
            # Apply only that decision; do not perform a different lookup here.
            for current_agent in matched_agents:
                current_agent.name = row["full_name"]
                # For a matricule shared across agencies, the imported row has
                # one agency label but the existing identities intentionally
                # retain their separate agency assignments.  Updating one
                # shared label on all of them would violate uq_agent_agency.
                if agency is not None and (decision == "UPDATE" or len({item.agency_id for item in matched_agents}) == 1):
                    current_agent.agency_id = agency.id
                matched_ids.add(current_agent.id)
            mapping_records = db.scalars(select(AgentMatricule).where(AgentMatricule.agent_id.in_(target_ids))).all()
            if not mapping_records:
                mapping_records = []
                for current_agent in matched_agents:
                    mapping_records.append(AgentMatricule(agent_id=current_agent.id))
                    db.add(mapping_records[-1])
            for mapping in mapping_records:
                mapping.agent_name = row["full_name"]
                mapping.normalized_name = normalized_agent_name_key(row["full_name"])
                mapping.matricule = row["matricule"]
                mapping.status = "MATCHED"
                mapping.source_sheet = "Sheet1"
                mapping.source_row = row["source_row"]
                mapping.anomaly = None
        elif decision == "NEW":
            agent = Agent(name=row["full_name"], agency_id=agency.id, is_active=True)
            db.add(agent); db.flush(); existing_agents[agent.id] = agent; matched_ids.add(agent.id)
            db.add(AgentMatricule(agent_id=agent.id, agent_name=row["full_name"], normalized_name=normalized_agent_name_key(row["full_name"]), matricule=row["matricule"], status="MATCHED", source_sheet="Sheet1", source_row=row["source_row"]))

        db.add(GpDirectoryEntry(import_id=audit.id, source_row=row["source_row"], matricule=row["matricule"], first_name=row["first_name"], last_name=row["last_name"], full_name=row["full_name"], email=row["email"], agency_name=row["agency_name"], manager=row["manager"], position=row["position"], source_status=row["source_status"], normalized_name=normalized_agent_name_key(row["full_name"]), agent_id=agent.id if agent else None, matched_agent_ids=target_ids or ([agent.id] if agent else []), match_status=decision, raw_data=row["raw_data"]))
    db.flush()
    absent = [{"agent_id": agent.id, "agent_name": agent.name, "agency_id": agent.agency_id} for agent in existing_agents.values() if agent.id not in matched_ids and agent.is_active]
    preview["activated_agent_count"] = activated_count
    resolved_agency_count = len(preview.get("agency_mappings", {}))
    return {
        "import_record": audit,
        "preview": preview,
        "absent_existing_agents": absent,
        "activated_agent_count": activated_count,
        "resolved_agency_count": resolved_agency_count,
        "remaining_anomalies": preview.get("anomalies", []),
    }
