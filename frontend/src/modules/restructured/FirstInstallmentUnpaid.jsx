import { useEffect, useMemo, useState } from "react";
import { FileDown, Search } from "lucide-react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import ChartViewport from "../../components/ChartViewport";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";

const INITIAL_FILTERS = { q: "", agency: "", agent: "", status: "", payment_type: "", amount_band: "", region: "", unpaid_min: "", limit: 20, offset: 0 };

function dateLabel(value) {
  if (!value) return "Non disponible";
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" }).format(new Date(`${value}T00:00:00`));
}

function dateTimeLabel(value) {
  if (!value) return "Non disponible";
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function Metric({ label, value, tone }) {
  return <article className={tone ? `metric ${tone}` : "metric"}><span className="metric-label">{label}</span><strong>{value}</strong></article>;
}

function Pager({ total, limit, offset, onPage }) {
  if (!total) return null;
  const first = offset + 1;
  const last = Math.min(offset + limit, total);
  return <div className="table-pagination"><span>{first}–{last} sur {total}</span><div><button className="icon-button" type="button" disabled={offset === 0} onClick={() => onPage(Math.max(0, offset - limit))}>Précédent</button><button className="icon-button" type="button" disabled={offset + limit >= total} onClick={() => onPage(offset + limit)}>Suivant</button></div></div>;
}

export default function FirstInstallmentUnpaid({ api, money, formatNumber, setNotice }) {
  const [filters, setFilters] = useState(INITIAL_FILTERS);
  const [payload, setPayload] = useState(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [retryAttempt, setRetryAttempt] = useState(0);
  const params = useMemo(() => Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== "" && value != null)), [filters]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadError(null);
    setPayload(null);
    api.firstInstallmentUnpaid(params, { signal: controller.signal }).then((value) => {
      if (!controller.signal.aborted) setPayload(value);
    }).catch((error) => {
      if (controller.signal.aborted || error?.name === "AbortError") return;
      setPayload(null);
      setLoadError(error);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [api, params, retryAttempt]);

  const update = (patch) => setFilters((previous) => ({ ...previous, ...patch, offset: 0 }));
  const kpis = payload?.kpis || {};
  const statusData = payload?.groups?.status || [];
  const typeData = payload?.groups?.payment_type || [];
  const regionData = payload?.groups?.region || [];
  const agencyData = payload?.groups?.agency || [];

  async function download() {
    try {
      const { blob, filename } = await api.downloadFirstInstallmentUnpaidExport(params);
      const href = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = href;
      anchor.download = filename || "premiere_echeance_impayee.xlsx";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(href);
    } catch (error) {
      setNotice?.(error.message, { tone: "error", autoHideMs: 5000 });
    }
  }

  if (loading || loadError || (payload && payload.status !== "READY")) {
    const message = loadError
      ? loadError.message
      : loading
        ? "Chargement des données…"
        : payload.message;
    return (
      <section className="planning-stack">
        <section className="panel table-panel">
          <div className="panel-header">
            <div><h3>Première échéance impayée</h3><p className="chart-subtitle">Suivi des crédits dont la première échéance réelle est arrivée à échéance sans être totalement réglée.</p></div>
          </div>
          <div className="chart-empty" role={loadError ? "alert" : "status"}>
            {loadError && <strong>Erreur de chargement</strong>}
            <p>{message}</p>
            {loadError && <button className="icon-button" type="button" onClick={() => setRetryAttempt((attempt) => attempt + 1)}>Réessayer</button>}
          </div>
        </section>
      </section>
    );
  }

  return (
    <section className="planning-stack">
      <section className="panel table-panel">
        <div className="panel-header">
          <div><h3>Première échéance impayée</h3><p className="chart-subtitle">Suivi des crédits dont la première échéance réelle est arrivée à échéance sans être totalement réglée.</p></div>
          <button className="icon-button" type="button" onClick={download} disabled={!payload || payload.status !== "READY"}><FileDown size={16} />Télécharger le rapport Excel</button>
        </div>
        <div className="orphaned-status-row"><span className="muted">MCR : {dateLabel(payload?.current_snapshot_date)}</span><span className="muted">Schedule : {dateTimeLabel(payload?.schedule_imported_at)}</span></div>
        {payload?.source_warning && <p className="planning-rules-message" role="status">{payload.source_warning}</p>}
        {payload && payload.status !== "READY" ? <div className="chart-empty">{payload.message}</div> : null}
      </section>

      {payload?.status === "READY" && <section className="kpi-grid expanded">
        <Metric label="Crédits concernés" value={formatNumber(kpis.total_contracts || 0)} />
        <Metric label="GLP total" value={money(kpis.total_glp || 0)} />
        <Metric label="Montant décaissé" value={money(kpis.total_disbursement_amount || 0)} />
        <Metric label="Première échéance impayée" value={formatNumber(kpis.unpaid_first_due || 0)} tone="risk" />
        <Metric label="Partiellement payée" value={formatNumber(kpis.partial_first_due || 0)} tone="warn" />
        <Metric label="Paiement flexible" value={formatNumber(kpis.flexible_contracts || 0)} />
        <Metric label="Paiement mensuel" value={formatNumber(kpis.monthly_contracts || 0)} />
        <Metric label="Échéances impayées" value={formatNumber(kpis.total_unpaid_installments || 0)} tone="risk" />
      </section>}

      {payload?.status === "READY" && <section className="restructured-chart-grid restructured-chart-grid-rich">
        {[["Par statut", statusData], ["Par type", typeData], ["Par région", regionData], ["Par agence", agencyData]].map(([title, data]) => <ChartViewport className="panel chart-panel" key={title}><h3>{title}</h3><ResponsiveContainer width="100%" height={250} minWidth={0}><BarChart data={data}><CartesianGrid strokeDasharray="4 4" /><XAxis dataKey="label" tick={{ fontSize: 12 }} /><YAxis allowDecimals={false} /><Tooltip /><Legend /><Bar dataKey="value" name="Crédits" fill="#1e5bb8" radius={[5, 5, 0, 0]} /></BarChart></ResponsiveContainer></ChartViewport>)}
      </section>}

      <section className="panel table-panel">
        <div className="restructured-tools-grid restructured-tools-grid-wide">
          <label className="search-box"><Search size={16} /><input placeholder="Contrat, client, CustomerID ou GP…" value={filters.q} onChange={(event) => update({ q: event.target.value })} /></label>
          <select value={filters.region} onChange={(event) => update({ region: event.target.value })}><option value="">Toutes les régions</option><option value="Nord">Nord</option><option value="Sud">Sud</option><option value="À confirmer">À confirmer</option></select>
          <select value={filters.agency} onChange={(event) => update({ agency: event.target.value })}><option value="">Toutes les agences</option>{(payload?.filters?.agencies || []).map((value) => <option key={value} value={value}>{value}</option>)}</select>
          <select value={filters.agent} onChange={(event) => update({ agent: event.target.value })}><option value="">Tous les GP</option>{(payload?.filters?.agents || []).map((value) => <option key={value} value={value}>{value}</option>)}</select>
          <select value={filters.status} onChange={(event) => update({ status: event.target.value })}><option value="">Tous les statuts</option><option>Impayé</option><option>Partiellement payé</option></select>
          <select value={filters.payment_type} onChange={(event) => update({ payment_type: event.target.value })}><option value="">Tous les types</option><option>Flexible</option><option>Paiement mensuel</option></select>
          <select value={filters.amount_band} onChange={(event) => update({ amount_band: event.target.value })}><option value="">Toutes les tranches</option><option>&lt; 20 000 DT</option><option>≥ 20 000 DT</option></select>
          <select value={filters.unpaid_min} onChange={(event) => update({ unpaid_min: event.target.value })}><option value="">Toutes les échéances</option><option value="1">Au moins 1</option><option value="2">Au moins 2</option><option value="3">Au moins 3</option></select>
        </div>
        <div className="table-scroll">
          <table className="credits-table">
            <thead>
              <tr><th>Agence</th><th>GP</th><th>Contrat</th><th>Client</th><th>CustomerID</th><th>Décaissement</th><th>Montant</th><th>GLP</th><th>Catégorie</th><th>Retard</th><th>1re échéance</th><th>Échéances impayées</th><th>Statut</th><th>Type</th><th>Paiements</th></tr>
            </thead>
            <tbody>
              {(payload?.items || []).map((item) => (
                <tr key={item.contract_no}>
                  <td>{item.agency_name}</td>
                  <td>{item.agent_name}</td>
                  <td>{item.contract_no}</td>
                  <td>{item.client_name}</td>
                  <td>{item.customer_id}</td>
                  <td>{dateLabel(item.disbursement_date)}</td>
                  <td>{money(item.disbursement_amount)}</td>
                  <td>{money(item.glp)}</td>
                  <td>{item.category_desc || "—"}</td>
                  <td>{formatNumber(item.days_overdue)} j</td>
                  <td>{dateLabel(item.first_due_date)}</td>
                  <td>{formatNumber(item.unpaid_installments_count)}</td>
                  <td><span className={`status-chip ${item.status === "Impayé" ? "status-chip-danger" : "status-chip-warning"}`}>{item.status}</span></td>
                  <td>{item.payment_type}</td><td><PaymentDetailsButton contractNo={item.contract_no}>Détails</PaymentDetailsButton></td>
                </tr>
              ))}
              {payload?.status === "READY" && payload.total === 0 && (
                <tr><td colSpan="15" className="muted">Aucun crédit ne correspond aux filtres.</td></tr>
              )}
            </tbody>
          </table>
        </div>
        <Pager total={payload?.total || 0} limit={payload?.limit || filters.limit} offset={payload?.offset || 0} onPage={(offset) => setFilters((previous) => ({ ...previous, offset }))} />
      </section>
    </section>
  );
}
