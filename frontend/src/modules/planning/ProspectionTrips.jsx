import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ExternalLink, MapPinned, Pencil, Plus, Save } from "lucide-react";
import DataTable from "./components/ui/DataTable";
import Drawer from "./components/ui/Drawer";
import PageHeader from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import usePlanningQuery from "./hooks/usePlanningQuery";

const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Tunis" });
const emptyForm = () => ({
  action_date: today(), action_type: "VISITER", visit_type: "PROSPECTION", prospect_name: "", prospect_phone: "",
  prospect_activity: "", object: "", description: "", governorate_code: "",
  delegation_code: "", travel_address: "", observations: "",
});
export default function ProspectionTrips({ api, user, notify, onOpenMissionOrder }) {
  const [page, setPage] = useState(0);
  const [geography, setGeography] = useState({ governorates: [], delegations: [] });
  const [form, setForm] = useState(emptyForm);
  const [editingAction, setEditingAction] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const submissionKey = useRef(null);
  const canCreate = user?.role === "portfolio_manager";

  const queryParams = useMemo(() => ({
    prospection_visits: true, without_contract: true, limit: 50, offset: page * 50,
  }), [page]);
  const query = usePlanningQuery(useCallback((params, signal) => api.planningActions(params, { signal }), [api]), queryParams);

  useEffect(() => {
    api.planningGeography().then((result) => setGeography(result || { governorates: [], delegations: [] })).catch((error) => notify(error.message, "error"));
  }, [api, notify]);

  const delegations = useMemo(() => (geography.delegations || []).filter((row) => !form.governorate_code || String(row.governorate_code) === String(form.governorate_code)), [form.governorate_code, geography.delegations]);
  const governorateLabels = useMemo(() => Object.fromEntries((geography.governorates || []).map((row) => [row.code, row.label])), [geography.governorates]);
  const delegationLabels = useMemo(() => Object.fromEntries((geography.delegations || []).map((row) => [row.code, row.label])), [geography.delegations]);

  function openCreate() { setEditingAction(null); setForm(emptyForm()); submissionKey.current = null; setDrawerOpen(true); }
  function openEdit(row) {
    setEditingAction(row);
    setForm({
      action_date: row.action_date || today(), action_type: ["CONTACTER", "VISITER"].includes(row.action_type) ? row.action_type : "VISITER",
      visit_type: row.visit_type || "PROSPECTION",
      prospect_name: row.client_name || "", prospect_phone: row.client_phone || "",
      prospect_activity: row.prospect_activity || "", object: row.prospection_object || "",
      description: row.prospection_description || "", governorate_code: row.governorate_code ? String(row.governorate_code) : "",
      delegation_code: row.delegation_code ? String(row.delegation_code) : "", travel_address: row.travel_address || "",
      observations: row.comment || "",
    });
    setDrawerOpen(true);
  }
  const closeDrawer = useCallback(() => {
    setDrawerOpen(false);
    setEditingAction(null);
    setForm(emptyForm());
    submissionKey.current = null;
  }, []);
  function updateForm(key, value) { setForm((current) => ({ ...current, [key]: value, ...(key === "governorate_code" ? { delegation_code: "" } : {}) })); }

  async function submit(event) {
    event.preventDefault(); setBusy(true);
    try {
      const payload = {
        action_date: form.action_date, action_type: form.action_type, visit_type: form.visit_type,
        prospect_name: form.prospect_name.trim() || null, prospect_phone: form.prospect_phone || null,
        prospect_activity: form.prospect_activity.trim() || null, object: form.object.trim(),
        description: form.description.trim() || null, governorate_code: Number(form.governorate_code),
        delegation_code: Number(form.delegation_code), travel_address: form.travel_address.trim(),
        observations: form.observations.trim() || null,
      };
      if (editingAction) {
        await api.updatePlanningProspection(editingAction.id, payload);
        notify("Visite modifiée et ordre de mission actualisé.", "success");
      } else {
        submissionKey.current ||= globalThis.crypto?.randomUUID?.() || `prospection-${Date.now()}`;
        await api.createPlanningProspection({ ...payload, idempotency_key: submissionKey.current });
        notify(form.action_type === "VISITER" ? "Visite planifiée et ajoutée à l’ordre de mission." : "Prise de contact planifiée.", "success");
      }
      closeDrawer(); await query.refresh();
    } catch (error) { notify(error.message, "error"); } finally { setBusy(false); }
  }

  const columns = [
    { key: "action_date", label: "Date", width: 120 }, { key: "agent_name", label: "GP", width: 180 },
    { key: "client_name", label: "Prospect / contact", minWidth: 190, render: (value) => value || "Non renseigné" },
    { key: "client_phone", label: "Téléphone", width: 130, render: (value) => value || "—" },
    { key: "governorate_code", label: "Gouvernorat", width: 150, render: (value) => governorateLabels[value] || "—" },
    { key: "delegation_code", label: "Délégation", width: 150, render: (value) => delegationLabels[value] || "—" },
    { key: "visit_type", label: "Type de visite", width: 150, render: (value) => value === "EVALUATION" ? "Évaluation" : "Prospection" },
    { key: "action_type", label: "Type d’action", width: 130, render: (value) => value === "CONTACTER" ? "Contacter" : value === "VISITER" ? "Visiter" : value }, { key: "prospection_object", label: "Objet", minWidth: 220 },
    { key: "status", label: "Statut", width: 110, render: (value) => value === "CANCELLED" ? "Annulé" : "Actif" },
    { key: "mission_order", label: "Ordre de mission", width: 170, render: (value) => value ? `N° ${value.id} · ${value.status}` : "—" },
  ];

  return <div className="planning-stack">
    <TopProgress active={query.refreshing || busy} label="Mise à jour des prospections" />
    <PageHeader eyebrow="PLANNING OPÉRATIONNEL" title="Prospection et évaluation" description="Planifiez une prise de contact ou une visite de prospection et d’évaluation." icon={MapPinned} actions={canCreate ? <button type="button" className="planning-button" onClick={openCreate}><Plus size={15} aria-hidden="true" />Planifier une action</button> : null} />
    <DataTable columns={columns} rows={query.data?.items || []} rowKey="id" loading={query.loading} refreshing={query.refreshing} error={query.error} ariaLabel="Déplacements de prospection" storageKey="planning-prospection-trips" emptyTitle="Aucune prospection planifiée" emptyMessage="Les déplacements de prospection enregistrés apparaîtront ici." pagination={{ page, pageSize: 50, total: query.data?.total || 0, onPage: setPage }} renderRowActions={(row) => <>{canCreate && row.status !== "CANCELLED" && <button type="button" className="planning-button secondary" onClick={() => openEdit(row)}><Pencil size={14} aria-hidden="true" />Modifier</button>}{row.mission_order && <button type="button" className="planning-button secondary" onClick={() => onOpenMissionOrder?.(row.mission_order.id)}><ExternalLink size={14} aria-hidden="true" />Voir l’ordre</button>}</>} />
    <Drawer open={drawerOpen} onClose={closeDrawer} title={editingAction ? "Modifier l’action" : "Planifier une action"} subtitle="Aucun contrat ni client MCR n’est requis." width={920}>
      <form className="planning-panel planning-action-form" onSubmit={submit}>
        <header className="planning-form-header"><div><span className="planning-eyebrow">{editingAction ? "MODIFICATION" : "NOUVELLE ACTION"}</span><h2>{editingAction ? "Modifier l’action" : "Informations de l’action"}</h2><p>GP concerné : {user?.full_name || "Compte connecté"}</p></div><span className="pl-badge pl-badge--info">{form.visit_type === "EVALUATION" ? "Évaluation" : "Prospection"}</span></header>
        <div className="planning-form-grid">
          <label>Date de l’action<input type="date" required value={form.action_date} onChange={(event) => updateForm("action_date", event.target.value)} /></label><label>Type de visite<select required value={form.visit_type} onChange={(event) => updateForm("visit_type", event.target.value)}><option value="PROSPECTION">Prospection</option><option value="EVALUATION">Évaluation</option></select></label>
          <label className="planning-form-span-2">Type d’action<select required value={form.action_type} onChange={(event) => updateForm("action_type", event.target.value)}><option value="CONTACTER">Contacter</option><option value="VISITER">Visiter</option></select></label>
          <label>Nom du prospect / contact <small>(facultatif)</small><input maxLength="512" value={form.prospect_name} onChange={(event) => updateForm("prospect_name", event.target.value)} /></label><label>Téléphone <small>(facultatif)</small><input inputMode="numeric" pattern="[0-9]{8}" maxLength="8" value={form.prospect_phone} onChange={(event) => updateForm("prospect_phone", event.target.value.replace(/\D/g, "").slice(0, 8))} placeholder="8 chiffres" /></label>
          <label className="planning-form-span-2">Activité ou secteur envisagé <small>(facultatif)</small><input maxLength="255" value={form.prospect_activity} onChange={(event) => updateForm("prospect_activity", event.target.value)} /></label><label className="planning-form-span-2">Objet de la prospection<input required maxLength="255" value={form.object} onChange={(event) => updateForm("object", event.target.value)} /></label><label className="planning-form-span-2">Description / objectif <small>(facultatif)</small><textarea rows="3" value={form.description} onChange={(event) => updateForm("description", event.target.value)} /></label>
          <label>Gouvernorat<select required value={form.governorate_code} onChange={(event) => updateForm("governorate_code", event.target.value)}><option value="">Sélectionner</option>{(geography.governorates || []).map((row) => <option key={row.code} value={row.code}>{row.label}</option>)}</select></label><label>Délégation<select required disabled={!form.governorate_code} value={form.delegation_code} onChange={(event) => updateForm("delegation_code", event.target.value)}><option value="">Sélectionner</option>{delegations.map((row) => <option key={row.code} value={row.code}>{row.label}</option>)}</select></label>
          <label className="planning-form-span-2">Adresse du déplacement<textarea required rows="2" maxLength="512" value={form.travel_address} onChange={(event) => updateForm("travel_address", event.target.value)} /></label><label className="planning-form-span-2">Observations <small>(facultatif)</small><textarea rows="3" value={form.observations} onChange={(event) => updateForm("observations", event.target.value)} /></label>
        </div>
        <div className="planning-form-actions"><button type="button" className="planning-button secondary" onClick={closeDrawer} disabled={busy}>Annuler</button><button type="submit" className="planning-button" disabled={busy}><Save size={15} aria-hidden="true" />{editingAction ? "Enregistrer les modifications" : "Planifier la prospection"}</button></div>
      </form>
    </Drawer>
  </div>;
}
