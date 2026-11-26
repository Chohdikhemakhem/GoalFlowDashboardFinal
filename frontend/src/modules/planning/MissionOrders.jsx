import { useCallback, useEffect, useState } from "react";
import { Check, ClipboardList, Download, History, Pencil, RefreshCw, X } from "lucide-react";
import DataTable from "./components/ui/DataTable";
import Drawer from "./components/ui/Drawer";
import FilterBar from "./components/ui/FilterBar";
import PageHeader from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";

function formatDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "Africa/Tunis" }).format(new Date(`${String(value).slice(0, 10)}T00:00:00`));
}

function formatMissionAddress(line, governorateLabels, delegationLabels) {
  return [
    line.travel_address && `Adresse : ${line.travel_address}`,
    delegationLabels[line.delegation_code] && `Délégation : ${delegationLabels[line.delegation_code]}`,
    governorateLabels[line.governorate_code] && `Gouvernorat : ${governorateLabels[line.governorate_code]}`,
  ].filter(Boolean).join("\n");
}

export default function MissionOrders({ api, user, notify }) {
  const [data, setData] = useState({ items: [], total: 0 });
  const [mappingReport, setMappingReport] = useState(null);
  const [filters, setFilters] = useState({ status: "", gp: "", date_from: "", date_to: "" });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [reconciling, setReconciling] = useState(false);
  const [completion, setCompletion] = useState(null);
  const [audit, setAudit] = useState(null);
  const [geography, setGeography] = useState({ governorates: [], delegations: [] });
  const [rules, setRules] = useState({ mission_visit_reasons: [] });

  useEffect(() => {
    api.planningGeography()
      .then((result) => setGeography(result || { governorates: [], delegations: [] }))
      .catch((err) => notify(err.message, "error"));
  }, [api, notify]);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [orders, report] = await Promise.all([
        api.missionOrders(Object.fromEntries(Object.entries(filters).filter(([, value]) => value))),
        api.missionOrderMatriculesReport(),
      ]);
      setData(orders || { items: [], total: 0 });
      setMappingReport(report);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [api, filters]);

  useEffect(() => { load(); }, [load]);

  async function download(order) {
    setBusyId(order.id);
    try {
      const { blob, filename } = await api.downloadMissionOrder(order.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || `ordre_mission_${order.id}.docx`;
      anchor.click();
      URL.revokeObjectURL(url);
      notify("Ordre de mission téléchargé.", "success");
      await load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function reconcile() {
    setReconciling(true);
    try {
      const report = await api.reconcileMissionOrderMatricules();
      setMappingReport(report);
      notify(`Rapprochement terminé : ${report.matched} GP rapprochés, ${report.pending} en attente.`, report.pending ? "warning" : "success");
      await load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setReconciling(false);
    }
  }

  async function openCompletion(order) {
    try {
      const [geo, actionRules] = await Promise.all([api.planningGeography(), api.planningActionRules()]);
      setGeography(geo || { governorates: [], delegations: [] });
      setRules(actionRules || { mission_visit_reasons: [] });
      setCompletion({ order, values: Object.fromEntries(order.lines.filter((line) => line.status === "ACTIVE").map((line) => [line.id, { ...line }])) });
    } catch (err) {
      notify(err.message, "error");
    }
  }

  async function saveCompletion(event) {
    event.preventDefault();
    if (!completion) return;
    setBusyId(completion.order.id);
    try {
      let saved = completion.order;
      for (const line of completion.order.lines.filter((entry) => entry.status === "ACTIVE")) {
        const value = completion.values[line.id];
        const patch = {};
        for (const field of ["travel_date", "travel_address", "governorate_code", "delegation_code", "client_phone", "action_type", "visit_type"]) {
          if ((value[field] ?? null) !== (line[field] ?? null)) patch[field] = value[field] || null;
        }
        if (Object.keys(patch).length) saved = await api.updateMissionOrderLine(completion.order.id, line.id, patch);
      }
      notify(saved.complete ? "Missions mises à jour. Toute modification importante doit être validée de nouveau." : `Informations enregistrées. Restent à compléter : ${(saved.missing || []).join(", ")}`, saved.complete ? "success" : "warning");
      setCompletion(null);
      await load();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setBusyId(null);
    }
  }

  async function decide(order, line, status) {
    const comment = status === "REJECTED" ? window.prompt("Motif du refus (facultatif)") : null;
    if (status === "REJECTED" && comment === null) return;
    setBusyId(order.id);
    try {
      await api.validateMissionOrderLine(order.id, line.id, { status, comment: comment || null });
      notify(status === "APPROVED" ? "Mission validée." : "Mission refusée.", status === "APPROVED" ? "success" : "warning");
      await load();
    } catch (err) { notify(err.message, "error"); } finally { setBusyId(null); }
  }

  async function openAudit(order, line) {
    try {
      const result = await api.missionOrderLineAudit(order.id, line.id);
      setAudit({ order, line, items: result.items || [] });
    } catch (err) { notify(err.message, "error"); }
  }

  const canReconcile = ["super_admin", "admin"].includes(user?.role);
  const canApprove = ["agency_manager", "regional_manager_nord", "regional_manager_sud"].includes(user?.role);
  const activeFilters = Object.fromEntries(Object.entries(filters).filter(([, value]) => value));
  const governorateLabels = Object.fromEntries((geography.governorates || []).map((row) => [row.code, row.label]));
  const delegationLabels = Object.fromEntries((geography.delegations || []).map((row) => [row.code, row.label]));
  const columns = [
    { key: "gp_name", label: "GP", width: 190, pinned: true },
    { key: "agency_name", label: "Agence", width: 170 },
    {
      key: "matricule",
      label: "Matricule",
      width: 140,
      render: (value, order) => value || <span className="planning-inline-warning">{order.matricule_status || "À confirmer"}</span>,
    },
    { key: "week_start", label: "Semaine", width: 130, render: (value) => formatDate(value) },
    {
      key: "lines",
      label: "Déplacements",
      minWidth: 260,
      render: (lines = []) => {
        const activeLines = lines.filter((line) => line.status === "ACTIVE");
        return (
          <details className="mission-order-details">
            <summary>{activeLines.length} déplacement(s)</summary>
            <ul className="mission-order-lines">
              {activeLines.map((line) => (
                <li key={line.id}>
                  {formatDate(line.travel_date)} · {line.client_name || "Client non renseigné"}
                  <span className="mission-order-line-address">{formatMissionAddress(line, governorateLabels, delegationLabels) || "Adresse à compléter"}</span>
                  · Motif : {line.action_type || line.visit_reason || "À compléter"}
                  {line.visit_type && <> · Type de visite : {line.visit_type === "EVALUATION" ? "Évaluation" : "Prospection"}</>}
                  <span className={`mission-order-status status-${String(line.validation_status || "PENDING").toLowerCase()}`}>{line.validation_status === "APPROVED" ? "Validée" : line.validation_status === "REJECTED" ? "Refusée" : "En attente"}</span>
                  <span className="planning-inline-actions">
                    {canApprove && <><button type="button" className="planning-button secondary" onClick={() => decide(order, line, "APPROVED")} disabled={busyId === order.id}><Check size={13} />Valider</button><button type="button" className="planning-button secondary" onClick={() => decide(order, line, "REJECTED")} disabled={busyId === order.id}><X size={13} />Refuser</button></>}
                    <button type="button" className="planning-button secondary" onClick={() => openAudit(order, line)}><History size={13} />Audit</button>
                  </span>
                </li>
              ))}
            </ul>
          </details>
        );
      },
    },
    {
      key: "status",
      label: "Statut",
      width: 145,
      render: (value, order) => (
        <span className="mission-order-status-stack">
          <span className={`mission-order-status status-${String(value).toLowerCase()}`}>{value === "DRAFT" ? "Brouillon" : value === "VALIDATED" ? "Validé" : "Annulé"}</span>
          {!order.complete && <small className="planning-inline-warning">Incomplet</small>}
          {order.pending_validation_line_ids?.length > 0 && <small className="planning-inline-warning">{order.pending_validation_line_ids.length} mission(s) à valider</small>}
        </span>
      ),
    },
  ];

  return (
    <div className="planning-stack mission-orders-page">
      <TopProgress active={loading} label="Chargement des ordres de mission" />
      <PageHeader
        eyebrow="PRÉPARATION DES DÉPLACEMENTS"
        title="Ordres de mission"
        description="Consultez, complétez et téléchargez les déplacements regroupés par GP, agence et semaine."
        icon={ClipboardList}
        meta={<span className="pl-badge pl-badge--neutral">{data.total || data.items.length} ordre(s)</span>}
        actions={<>
          {canReconcile && <button type="button" className="planning-button secondary" onClick={reconcile} disabled={reconciling}>
            <RefreshCw size={14} aria-hidden="true" /> {reconciling ? "Rapprochement…" : "Rapprocher les matricules"}
          </button>}
          <button type="button" className="planning-button secondary" onClick={load} disabled={loading}><RefreshCw size={14} aria-hidden="true" />Actualiser</button>
        </>}
      />

      <FilterBar
        filters={activeFilters}
        labels={{ status: () => "Statut", gp: () => "GP", date_from: () => "Du", date_to: () => "Au" }}
        onRemove={(key) => setFilters((current) => ({ ...current, [key]: "" }))}
        onReset={() => setFilters({ status: "", gp: "", date_from: "", date_to: "" })}
      >
        <label>Statut<select value={filters.status} onChange={(event) => setFilters((current) => ({ ...current, status: event.target.value }))}><option value="">Tous</option><option value="DRAFT">Brouillon</option><option value="VALIDATED">Validé</option><option value="CANCELLED">Annulé</option></select></label>
        <label>GP<input value={filters.gp} onChange={(event) => setFilters((current) => ({ ...current, gp: event.target.value }))} placeholder="Nom du GP" /></label>
        <label>Du<input type="date" value={filters.date_from} onChange={(event) => setFilters((current) => ({ ...current, date_from: event.target.value }))} /></label>
        <label>Au<input type="date" value={filters.date_to} onChange={(event) => setFilters((current) => ({ ...current, date_to: event.target.value }))} /></label>
      </FilterBar>

      {mappingReport && mappingReport.pending > 0 && <div className="planning-warning" role="status">{mappingReport.pending} correspondance(s) matricule nécessitent une correction ; les documents concernés restent incomplets.</div>}
      <DataTable
        columns={columns}
        rows={data.items}
        rowKey="id"
        loading={loading}
        error={error ? new Error(error) : null}
        ariaLabel="Ordres de mission"
        storageKey="mission-orders"
        emptyTitle="Aucun ordre de mission"
        emptyMessage="Aucun ordre de mission n’est accessible avec ces filtres."
        renderRowActions={(order) => <>
          {order.status === "DRAFT" && <button type="button" className="planning-button secondary" onClick={() => openCompletion(order)} disabled={busyId === order.id}><Pencil size={14} aria-hidden="true" />Modifier</button>}
          {order.status !== "CANCELLED" && <button type="button" className="planning-button secondary mission-order-download-button" onClick={() => download(order)} disabled={busyId === order.id || !order.download_available} aria-busy={busyId === order.id ? "true" : "false"} title={!order.complete ? order.missing.join(", ") : order.pending_validation_line_ids?.length ? `Missions à valider : ${order.pending_validation_line_ids.join(", ")}` : "Télécharger l’ordre de mission"}><Download size={15} aria-hidden="true" />{busyId === order.id ? "Préparation…" : "Télécharger"}</button>}
        </>}
      />

      <Drawer
        open={Boolean(completion)}
        onClose={() => setCompletion(null)}
        title={completion ? `Compléter l’ordre de mission · ${completion.order.gp_name}` : "Compléter l’ordre de mission"}
        subtitle="Les modifications importantes réinitialisent la validation individuelle de la mission."
        width={920}
      >
      {completion && (
        <form className="planning-form-grid" onSubmit={saveCompletion}>
          {completion.order.lines.filter((line) => line.status === "ACTIVE").map((line) => {
            const value = completion.values[line.id];
            const delegations = geography.delegations.filter((entry) => String(entry.governorate_code) === String(value.governorate_code));
            const set = (field, next) => setCompletion((current) => ({ ...current, values: { ...current.values, [line.id]: { ...current.values[line.id], [field]: next } } }));
            return <fieldset key={line.id} className="planning-form-span-2"><legend>{line.client_name || "Client"} · {formatDate(line.travel_date)}</legend><div className="planning-form-grid">
              <label>Date<input type="date" value={String(value.travel_date || "").slice(0, 10)} required onChange={(event) => set("travel_date", event.target.value)} /></label>
              <label>Motif / action<select value={value.action_type || "VISITER"} required onChange={(event) => set("action_type", event.target.value)}><option value="VISITER">Visiter</option><option value="CONTACTER">Contacter</option></select></label>
              <label>Type de visite<select value={value.visit_type || "PROSPECTION"} required onChange={(event) => set("visit_type", event.target.value)}><option value="PROSPECTION">Prospection</option><option value="EVALUATION">Évaluation</option></select></label>
              <label className="planning-form-span-2">Adresse<input value={value.travel_address || ""} required onChange={(event) => set("travel_address", event.target.value)} /></label>
              <label>Gouvernorat<select value={value.governorate_code || ""} required onChange={(event) => { set("governorate_code", event.target.value ? Number(event.target.value) : null); set("delegation_code", null); }}><option value="">Sélectionner</option>{geography.governorates.map((entry) => <option key={entry.code} value={entry.code}>{entry.label}</option>)}</select></label>
              <label>Délégation<select value={value.delegation_code || ""} required={!value.governorate_code} onChange={(event) => set("delegation_code", event.target.value ? Number(event.target.value) : null)}><option value="">Sélectionner</option>{delegations.map((entry) => <option key={entry.code} value={entry.code}>{entry.label}</option>)}</select></label>
              <label>Téléphone client<input inputMode="numeric" pattern="[0-9]{8}" maxLength="8" value={value.client_phone || ""} required onChange={(event) => set("client_phone", event.target.value.replace(/\D/g, "").slice(0, 8))} /></label>
            </div></fieldset>;
          })}
          <p className="planning-warning">Éléments encore incomplets : {completion.order.missing.join(", ")}.</p>
          <div className="planning-form-actions planning-form-span-2"><button className="planning-button secondary" type="button" onClick={() => setCompletion(null)}>Annuler</button><button className="planning-button" type="submit" disabled={busyId === completion.order.id}>Enregistrer les modifications</button></div>
        </form>
      )}
      </Drawer>
      <Drawer open={Boolean(audit)} onClose={() => setAudit(null)} title="Audit de la mission" subtitle={audit ? `${audit.order.gp_name} · mission ${audit.line.id}` : ""} width={720}>
        <div className="planning-stack">
          {(audit?.items || []).length === 0 ? <p className="planning-empty">Aucune modification enregistrée.</p> : <ul className="mission-order-lines">{audit.items.map((entry) => <li key={entry.id}><strong>{entry.event_type}</strong> · {entry.field_name}<br /><span>{entry.old_value || "—"} → {entry.new_value || "—"}</span><br /><small>{entry.actor_name} ({entry.actor_role}) · {new Date(entry.created_at).toLocaleString("fr-FR")}</small></li>)}</ul>}
        </div>
      </Drawer>
    </div>
  );
}
