import { useEffect, useRef, useState } from "react";
import { CalendarClock, MapPin, MessageSquareText, Save } from "lucide-react";
import { api } from "../../api";
import { actionLabel } from "./components/actionLabels";
import TopProgress from "./components/ui/TopProgress";

const ACTION_TYPES = [
  "CONTACTE", "NON_CONTACTE", "PROMESSE_DE_PAIEMENT", "PAIEMENT_EFFECTUE",
  "VISITE_EFFECTUEE", "DEPLACEMENT", "CLIENT_INJOIGNABLE", "DIFFICULTE_IDENTIFIEE", "ESCALADE",
];
const ACTION_TYPES_WITH_MISSION = ["VISITE_EFFECTUEE", "DEPLACEMENT"];
const ACTION_CREATOR_ROLES = ["super_admin", "admin", "regional_manager_nord", "regional_manager_sud", "agency_manager", "portfolio_manager"];

export default function ActionForm({ api: apiProp, user, item, editingAction = null, expectedVisit, onSaved, onCancel, notify }) {
  const planningApi = apiProp || api;
  const isEditing = Boolean(editingAction?.id);
  const canCreate = ACTION_CREATOR_ROLES.includes(user?.role);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionType, setActionType] = useState(editingAction?.action_type || ACTION_TYPES[0]);
  const [geography, setGeography] = useState({ governorates: [], delegations: [] });
  const [actionRules, setActionRules] = useState({ mission_visit_reasons: [] });
  const [geographyError, setGeographyError] = useState("");
  const [governorateCode, setGovernorateCode] = useState("");
  const [delegationCode, setDelegationCode] = useState("");
  const [clientPhone, setClientPhone] = useState("");
  const [travelAddress, setTravelAddress] = useState("");
  const [visitReason, setVisitReason] = useState("");
  const submissionKey = useRef(null);
  const requiresMissionAddress = ACTION_TYPES_WITH_MISSION.includes(actionType);

  useEffect(() => {
    let active = true;
    Promise.all([planningApi.planningGeography(), planningApi.planningActionRules()])
      .then(([geo, rules]) => {
        if (!active) return;
        setGeography(geo || { governorates: [], delegations: [] });
        setActionRules(rules || { mission_visit_reasons: [] });
      })
      .catch((error) => active && setGeographyError(error.message || "Référentiel géographique indisponible."));
    return () => { active = false; };
  }, [planningApi]);

  useEffect(() => {
    submissionKey.current = null;
  }, [item?.contract_no, item?.snapshot_date, editingAction?.id]);

  useEffect(() => {
    if (!editingAction) return;
    setActionType(editingAction.action_type || ACTION_TYPES[0]);
    setGovernorateCode(editingAction.governorate_code ? String(editingAction.governorate_code) : "");
    setDelegationCode(editingAction.delegation_code ? String(editingAction.delegation_code) : "");
    setClientPhone(editingAction.client_phone || "");
    setTravelAddress(editingAction.travel_address || "");
    setVisitReason(editingAction.visit_reason || "");
    setMessage("");
  }, [editingAction]);

  useEffect(() => {
    if (expectedVisit?.expected_visit_type === "POST_DISBURSEMENT") {
      setActionType("VISITE_EFFECTUEE");
      setVisitReason("Visite post décaissement");
    }
  }, [expectedVisit?.visit_expectation_id]);

  useEffect(() => {
    if (!requiresMissionAddress) {
      setGovernorateCode("");
      setDelegationCode("");
      setClientPhone("");
      setTravelAddress("");
      setVisitReason("");
    }
  }, [requiresMissionAddress]);

  if (!isEditing && !canCreate) return <p className="planning-empty">Votre profil peut consulter les actions, mais ne peut pas en enregistrer.</p>;
  if (!item && !isEditing) return <p className="planning-empty">Choisissez d'abord un dossier dans Planning du jour.</p>;

  const delegations = (geography.delegations || []).filter(
    (row) => String(row.governorate_code) === String(governorateCode),
  );

  async function save(event) {
    event.preventDefault();
    const formData = new FormData(event.currentTarget);
    if (requiresMissionAddress && (!visitReason || !travelAddress.trim() || !governorateCode || !delegationCode || !/^\d{8}$/.test(clientPhone))) {
      setMessage("Saisissez l’adresse du déplacement et sélectionnez le motif, le gouvernorat, la délégation et un téléphone client de 8 chiffres.");
      return;
    }
    if (!submissionKey.current) {
      submissionKey.current = globalThis.crypto?.randomUUID?.() || `planning-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    }
    setBusy(true);
    setMessage("");
    try {
      const payload = {
        action_date: formData.get("action_date"),
        action_type: actionType,
        result: formData.get("result") || null,
        comment: formData.get("comment") || null,
        promise_flag: actionType === "PROMESSE_DE_PAIEMENT",
        promise_amount: formData.get("promise_amount") ? Number(formData.get("promise_amount")) : null,
        promise_date: formData.get("promise_date") || null,
        next_action: formData.get("next_action") || null,
        next_action_date: formData.get("next_action_date") || null,
        governorate_code: requiresMissionAddress ? Number(governorateCode) : null,
        delegation_code: requiresMissionAddress ? Number(delegationCode) : null,
        client_phone: requiresMissionAddress ? clientPhone : null,
        visit_reason: requiresMissionAddress ? visitReason : null,
        travel_address: requiresMissionAddress ? travelAddress.trim() : null,
      };
      const saved = isEditing
        ? await planningApi.updatePlanningAction(editingAction.id, payload)
        : await planningApi.createPlanningAction({
          ...payload,
          contract_no: item.contract_no,
          snapshot_date: item.snapshot_date,
          week_item_id: item.weekly_item ? item.id : null,
          idempotency_key: submissionKey.current,
        });
      setMessage(isEditing ? "Action mise à jour." : saved?.mission_order ? "Action enregistrée et ligne d'ordre de mission créée." : "Action ajoutée à l'historique.");
      notify(isEditing ? "Action modifiée et ordre de mission synchronisé." : saved?.mission_order ? "Action enregistrée · ligne OM créée." : "Action enregistrée.", "success");
      submissionKey.current = null;
      onSaved?.();
    } catch (error) {
      setMessage(error.message);
      notify(isEditing ? "Échec de la modification de l'action." : "Échec de l'enregistrement de l'action.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="planning-panel planning-action-form" onSubmit={save}>
      <TopProgress active={busy} label="Enregistrement de l'action" />
      <header className="planning-form-header">
        <div>
          <span className="planning-eyebrow">{isEditing ? "MODIFICATION" : "NOUVELLE ACTION"}</span>
          <h2>{isEditing ? "Modifier l’action" : "Saisie d’action"}</h2>
          <p>{isEditing ? "Les modifications sont répercutées dans l’ordre de mission associé." : "Renseignez le résultat obtenu et la prochaine étape utile pour le dossier."}</p>
        </div>
        <span className="pl-badge pl-badge--info">Contrat {(item || editingAction).contract_no}</span>
      </header>

      <section className="planning-form-section" aria-labelledby="action-main-title">
        <div className="planning-form-section-title"><MessageSquareText size={17} aria-hidden="true" /><div><h3 id="action-main-title">Action réalisée</h3><p>Informations principales du contact ou du traitement.</p></div></div>
        <div className="planning-form-grid">
          <label>
            Date d'action
            <input name="action_date" type="date" defaultValue={editingAction?.action_date || new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Tunis" })} required />
          </label>
          <label>
            Type
            <select name="action_type" value={actionType} onChange={(event) => setActionType(event.target.value)}>
              {ACTION_TYPES.map((type) => <option key={type} value={type}>{actionLabel(type)}</option>)}
            </select>
          </label>
          <label className="planning-form-span-2">
            Résultat
            <input name="result" defaultValue={editingAction?.result || ""} placeholder="Résultat constaté ou réponse du client" />
          </label>
        </div>
      </section>

      {requiresMissionAddress && (
        <section className="planning-form-section is-highlighted" aria-labelledby="action-travel-title">
          <div className="planning-form-section-title"><MapPin size={17} aria-hidden="true" /><div><h3 id="action-travel-title">Informations de déplacement</h3><p>Champs nécessaires à la génération de l’ordre de mission.</p></div></div>
          <div className="planning-form-grid">
          <label>
            Motif du déplacement
            <select required value={visitReason} onChange={(event) => setVisitReason(event.target.value)}>
              <option value="">Sélectionner un motif</option>
              {(actionRules.mission_visit_reasons || []).filter((reason) => reason !== "Prospection").map((reason) => <option key={reason} value={reason}>{reason}</option>)}
            </select>
          </label>
          <label className="planning-form-span-2">
            Adresse du déplacement
            <textarea
              name="travel_address"
              rows="2"
              value={travelAddress}
              onChange={(event) => setTravelAddress(event.target.value)}
              placeholder="Lieu réel de la visite"
              maxLength={512}
              required
            />
          </label>
          <label>
            Gouvernorat
            <select required value={governorateCode} onChange={(event) => { setGovernorateCode(event.target.value); setDelegationCode(""); }}>
              <option value="">Sélectionner un gouvernorat</option>
              {(geography.governorates || []).map((row) => <option key={row.code} value={row.code}>{row.label}</option>)}
            </select>
          </label>
          <label>
            Délégation
            <select required disabled={!governorateCode} value={delegationCode} onChange={(event) => setDelegationCode(event.target.value)}>
              <option value="">{governorateCode ? "Sélectionner une délégation" : "Sélectionnez d'abord le gouvernorat"}</option>
              {delegations.map((row) => <option key={row.code} value={row.code}>{row.label}</option>)}
            </select>
          </label>
          <label>
            Téléphone client
            <input
              name="client_phone"
              inputMode="numeric"
              pattern="[0-9]{8}"
              maxLength={8}
              value={clientPhone}
              onChange={(event) => setClientPhone(event.target.value.replace(/\D/g, "").slice(0, 8))}
              placeholder="8 chiffres"
              required
            />
          </label>
          
          {geographyError && <small className="planning-error planning-form-span-2">{geographyError}</small>}
          </div>
        </section>
      )}

      <section className="planning-form-section" aria-labelledby="action-followup-title">
        <div className="planning-form-section-title"><CalendarClock size={17} aria-hidden="true" /><div><h3 id="action-followup-title">Engagement et suivi</h3><p>Promesse éventuelle, prochaine action et commentaire de suivi.</p></div></div>
        <div className="planning-form-grid">
          <label>
            Montant promis (DT)
            <input name="promise_amount" type="number" min="0.01" step="0.01" defaultValue={editingAction?.promise_amount ?? ""} />
          </label>
          <label>
            Date de promesse
            <input name="promise_date" type="date" defaultValue={editingAction?.promise_date || ""} />
          </label>
          <label>
            Prochaine action
            <input name="next_action" defaultValue={editingAction?.next_action || ""} />
          </label>
          <label>
            Date de prochaine action
            <input name="next_action_date" type="date" defaultValue={editingAction?.next_action_date || ""} />
          </label>
          <label className="planning-form-span-2">
            Commentaire
            <textarea name="comment" rows="4" defaultValue={editingAction?.comment || ""} placeholder="Contexte utile pour le prochain suivi" />
          </label>
        </div>
      </section>

      <div className="planning-form-actions">
        {message && <span className="planning-form-message" role="status">{message}</span>}
        {isEditing && onCancel && <button type="button" className="planning-button secondary" onClick={onCancel} disabled={busy}>Annuler</button>}
        <button type="submit" className={`planning-button${busy ? " is-busy" : ""}`} disabled={busy} aria-busy={busy ? "true" : "false"}>
          {busy ? <><span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" /><span className="planning-button-label">Enregistrement…</span></> : <><Save size={15} aria-hidden="true" />{isEditing ? "Enregistrer les modifications" : "Enregistrer l’action"}</>}
        </button>
      </div>
    </form>
  );
}
