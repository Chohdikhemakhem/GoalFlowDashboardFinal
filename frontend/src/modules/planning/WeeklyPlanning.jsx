import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, CalendarCheck2, CalendarPlus, CalendarRange, CheckCircle2, Download, FileWarning, Percent } from "lucide-react";
import { api } from "../../api";
import PriorityBadge from "./components/PriorityBadge";
import { EvolutionValue, StatusBadge } from "./components/ui/KpiCard";
import KpiCard from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import FilterBar from "./components/ui/FilterBar";
import PageHeader, { SectionHeader } from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";
import usePlanningQuery, { useDebouncedValue } from "./hooks/usePlanningQuery";

const PAR_LEVELS = ["PREVENTIF", "EARLY_WARNING", "EARLY_PAR", "PAR30", "PAR60", "PAR90", "PAR120", "PAR180", "PAR365+"];

const day = (value) => (value
  ? new Date(`${value}T00:00:00Z`).toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" })
  : "—");

const FILTER_LABELS = {
  priority: (value) => value === "P1,P2" ? "Priorités P1 + P2" : "Priorité",
  par_level: () => "Tranche PAR",
  status: () => "Statut",
  signal: () => "Signal",
  search: () => "Recherche",
};

export default function WeeklyPlanning({ api: apiProp, weekStart, user, money, initialFilters = {}, onOpen, notify }) {
  const [filters, setFilters] = useState(() => ({
    priority: "",
    par_level: "",
    signal: "",
    status: "",
    search: "",
    limit: 50,
    offset: 0,
    ...initialFilters,
  }));
  const [baseline, setBaseline] = useState("");
  const [exporting, setExporting] = useState(false);
  const [creating, setCreating] = useState(false);

  const debouncedSearch = useDebouncedValue(filters.search || "", 300);

  const queryParams = useMemo(() => {
    const entries = Object.entries({
      week_start: weekStart,
      priority: filters.priority,
      par_level: filters.par_level,
      signal: filters.signal,
      status: filters.status,
      search: debouncedSearch,
      limit: filters.limit || 50,
      offset: filters.offset || 0,
    }).filter(([, value]) => value !== "" && value != null);
    return Object.fromEntries(entries);
  }, [weekStart, filters, debouncedSearch]);

  const query = usePlanningQuery(
    useCallback((params, signal) => api.planningCurrentWeek(params, { signal }), []),
    queryParams,
  );

  const data = query.data;
  const rows = data?.items || [];
  const total = data?.total || 0;
  const week = data?.week;

  const activeFilters = Object.fromEntries(
    Object.entries(filters).filter(([key, value]) => !["limit", "offset"].includes(key) && value !== "" && value != null),
  );

  const columns = useMemo(() => [
    {
      key: "priority_planned",
      label: "Priorité figée",
      width: 130,
      pinned: true,
      render: (value, row) => (
        <span style={{ display: "grid", gap: 4 }}>
          <PriorityBadge value={value} />
          {row.priority_current && Number(String(row.priority_current).slice(1)) < Number(String(value).slice(1)) && (
            <span className="planning-warning" style={{ fontSize: 12 }}>Aggravé depuis la base</span>
          )}
        </span>
      ),
    },
    {
      key: "expected_visit_type",
      label: "Visite attendue",
      width: 210,
      render: (value, row) => value === "POST_DISBURSEMENT" ? (
        <span style={{ display: "grid", gap: 4 }}>
          <strong>VISITE POST DÉCAISSEMENT</strong>
            <span className="planning-warning" style={{ fontSize: 12 }}>Priorité 1 — Critique</span>
            <span className="planning-muted" style={{ fontSize: 12 }}>Date cible : {day(row.expected_visit_due_date)}</span>
            <span className="planning-muted" style={{ fontSize: 12 }}>À réaliser avant le : {day(row.expected_visit_deadline_date)}</span>
            <span className="planning-muted" style={{ fontSize: 12 }}>Décaissement : {day(row.expected_visit_disbursement_date)}</span>
        </span>
      ) : "—",
    },
    {
      key: "expected_visit_status",
      label: "Statut visite",
      width: 130,
      render: (value) => ({ TO_PLAN: "À planifier", PLANNED: "Planifiée", REALIZED: "Réalisée", OVERDUE: "En retard", CANCELLED: "Annulée" }[value] || "—"),
    },
    { key: "contract_no", label: "Contrat", width: 150, pinned: true, copyable: true },
    { key: "payment_details", label: "Paiements", width: 120, alwaysVisible: true, render: (value, row) => <PaymentDetailsButton contractNo={row.contract_no} className="planning-button secondary">Paiements</PaymentDetailsButton> },
    { key: "client_name", label: "Client", width: 200, render: (value, row) => value || row.client_id || "Client non renseigné" },
    {
      key: "agent_name",
      label: "DAO / agence",
      width: 210,
      render: (value, row) => `${value || "—"} · ${row.agency_name || "—"}`,
    },
    {
      key: "dpd",
      label: "DPD base → courant",
      width: 150,
      align: "right",
      render: (value, row) => `${row.start_dpd ?? "—"} → ${row.current_dpd ?? "—"}`,
    },
    {
      key: "glp",
      label: "GLP base → courant (DT)",
      width: 170,
      align: "right",
      render: (value, row) => `${money(row.start_glp)} → ${money(row.current_glp)}`,
    },
    {
      key: "latest_glp",
      label: "Référence → dernier MCR",
      width: 250,
      render: (value, row) => (
        <EvolutionValue
          evolution={row.comparison?.glp}
          formatValue={(amount) => `${money(amount)} DT`}
        />
      ),
    },
    {
      key: "latest_risk",
      label: "Risque / score dernier MCR",
      width: 180,
      render: (value, row) => row.latest_mcr ? (
        <span className="planning-latest-risk">
          <span>{row.latest_mcr.par_level || "PAR —"} · {row.latest_mcr.priority || "Priorité —"}</span>
          <span>Score {row.latest_mcr.score ?? "—"}</span>
        </span>
      ) : "—",
    },
    {
      key: "current_par_level",
      label: "PAR courant",
      width: 150,
      render: (value, row) => (
        <span style={{ display: "grid", gap: 4 }}>
          {value || "Donnée absente"}
          {row.par_level_changed_since_baseline && <span className="planning-warning" style={{ fontSize: 12 }}>Changement depuis la base</span>}
        </span>
      ),
    },
    {
      key: "evolution",
      label: "Évolution",
      width: 200,
      render: (value, row) => (
        <span style={{ display: "grid", gap: 4 }}>
          <span className="planning-numeric">ΔDPD {row.dpd_change_since_baseline ?? "—"} · ΔGLP {money(row.glp_change_since_baseline)}</span>
          {row.absent_from_latest_mcr && <span className="planning-warning" style={{ fontSize: 12 }}>Absent du dernier MCR</span>}
        </span>
      ),
    },
    { key: "recommended_action", label: "Action recommandée figée", minWidth: 240, render: (value) => value || "—" },
    { key: "status", label: "Statut", width: 120, render: (value) => <StatusBadge value={value === "REGULARIZED" ? "REGULARIZED" : value} /> },
    {
      key: "actions",
      label: "Actions",
      width: 110,
      alwaysVisible: true,
      render: (value, row) => (
        <button
          type="button"
          className="planning-button secondary"
          style={{ minHeight: 32 }}
          onClick={(event) => {
            event.stopPropagation();
            onOpen?.(row, { rows, index: rows.findIndex((item) => item.id === row.id) });
          }}
        >
          Ouvrir
        </button>
      ),
    },
  ], [money, onOpen]);

  function resetFilters() {
    setFilters((current) => ({ ...current, priority: "", par_level: "", signal: "", status: "", search: "", offset: 0 }));
  }

  function removeFilter(key) {
    setFilters((current) => ({ ...current, [key]: "", offset: 0 }));
  }

  async function handleExport() {
    setExporting(true);
    try {
      const params = Object.fromEntries(
        Object.entries({
          week_start: weekStart,
          priority: filters.priority,
          par_level: filters.par_level,
          signal: filters.signal,
          status: filters.status,
          search: debouncedSearch,
        }).filter(([, value]) => value !== "" && value != null),
      );
      const { blob, filename } = await api.downloadPlanningWeek(params);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || "planning_semaine.xlsx";
      anchor.click();
      URL.revokeObjectURL(url);
      notify("Export hebdomadaire téléchargé.", "success");
    } catch (error) {
      notify("Échec de l'export hebdomadaire.", "error");
    } finally {
      setExporting(false);
    }
  }

  async function createWeek(event) {
    event.preventDefault();
    if (!window.confirm("Confirmer la création du planning de la semaine avec le snapshot sélectionné ?")) return;
    setCreating(true);
    try {
      await api.generatePlanningWeek({ week_start: weekStart || undefined, snapshot_date: baseline || data.baseline_requested_date, confirm: true });
      query.refresh();
      notify("Planning de la semaine créé.", "success");
    } catch (error) {
      notify("Échec de la création de la semaine.", "error");
    } finally {
      setCreating(false);
    }
  }

  if (query.loading && !data) {
    return (
      <div className="planning-stack">
        <TopProgress active label="Chargement du planning hebdomadaire" />
        <div className="planning-kpi-grid">
          {[0, 1, 2].map((index) => <div key={index} className="planning-skeleton planning-skeleton-kpi" />)}
        </div>
        <div className="planning-skeleton planning-skeleton-panel" />
      </div>
    );
  }

  if (data && !week) {
    return (
      <div className="planning-stack">
        <TopProgress active={query.refreshing} label="Rafraîchissement du planning hebdomadaire" />
        {query.error && (
          <div className="planning-error" role="alert">
            <div>
              <strong>Une erreur est survenue.</strong>
              <p style={{ margin: "4px 0 0" }}>{query.error.message}</p>
            </div>
            <button className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        )}
        <div className="planning-state-block" role="status">
          <span className="planning-state-icon" aria-hidden="true">
            <FileWarning size={22} />
          </span>
          <h3>Planning de la semaine pas encore créé</h3>
          <p>
            En attente du MCR du samedi {day(data.baseline_requested_date)}.
            {data.baseline_missing_policy === "USE_LATEST_BEFORE"
              ? " Une base antérieure peut être utilisée selon la configuration."
              : " Aucun planning ne sera généré avant son import."}
          </p>
        </div>
        {user?.role === "super_admin" && (
          <form className="planning-panel planning-inline-form" onSubmit={createWeek}>
            <strong>Création du planning · intervention super admin</strong>
            <label>
              Snapshot de base choisi
              <input type="date" value={baseline || data.baseline_requested_date || ""} onChange={(event) => setBaseline(event.target.value)} />
            </label>
            <button type="submit" className={`planning-button${creating ? " is-busy" : ""}`} disabled={creating} aria-busy={creating ? "true" : "false"}>
              {creating ? (
                <>
                  <span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" />
                  <span className="planning-button-label">Création…</span>
                </>
              ) : (
                <>
                  <CalendarPlus size={14} aria-hidden="true" />
                  Créer la semaine avec confirmation
                </>
              )}
            </button>
          </form>
        )}
      </div>
    );
  }

  if (query.error && !data) {
    return (
      <div className="planning-stack">
        <div className="planning-state-block is-error" role="alert">
          <span className="planning-state-icon" aria-hidden="true"><FileWarning size={22} /></span>
          <h3>Planning hebdomadaire indisponible</h3>
          <p>{query.error.message}</p>
          <div className="planning-state-actions">
            <button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        </div>
      </div>
    );
  }

  const exact = week.baseline_is_exact === true;
  const approximate = week.baseline_is_exact === false;
  const baselineLabel = exact
    ? `Base : MCR du ${day(week.baseline_requested_date || week.baseline_snapshot_date)}`
    : approximate
      ? `Base : MCR du ${day(week.baseline_snapshot_date)} au lieu du ${day(week.baseline_requested_date)}`
      : `Base : MCR du ${day(week.baseline_snapshot_date)} · exactitude historique inconnue`;
  const summary = data.summary || {};

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing} label="Rafraîchissement du planning hebdomadaire" />

      <PageHeader
        eyebrow="PLANNING OPÉRATIONNEL"
        title="Planning de la semaine"
        description="Priorisez les dossiers, suivez leur traitement et ouvrez le détail sans quitter la vue."
        icon={CalendarRange}
        meta={<>
          <span className="pl-badge pl-badge--info"><CalendarCheck2 size={14} aria-hidden="true" />{day(week.week_start)} → {day(week.week_end)}</span>
          <span className={`pl-badge ${exact ? "pl-badge--success" : "pl-badge--warning"}`}>{baselineLabel}</span>
        </>}
        actions={<>
          <span className="planning-muted">{week.read_only ? "Lecture seule" : "Semaine ouverte"}</span>
          <button
            type="button"
            className={`planning-button secondary${exporting ? " is-busy" : ""}`}
            onClick={handleExport}
            disabled={exporting}
            aria-busy={exporting ? "true" : "false"}
          >
            {exporting ? (
              <>
                <span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" />
                <span className="planning-button-label">Export…</span>
              </>
            ) : (
              <>
                <Download size={14} aria-hidden="true" />
                Exporter cette semaine
              </>
            )}
          </button>
        </>}
      />

      {query.error && (
        <div className="planning-error" role="alert">
          <div>
            <strong>Le rafraîchissement a échoué.</strong>
            <p style={{ margin: "4px 0 0" }}>{query.error.message} Les données affichées restent disponibles.</p>
          </div>
          <button className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
        </div>
      )}

      <div className="planning-kpi-grid">
        <KpiCard label="Dossiers prioritaires planifiés" value={summary.planned ?? 0} icon={CalendarCheck2} tone="info" />
        <KpiCard label="Traités ou régularisés" value={summary.treated ?? 0} icon={CheckCircle2} tone="success" />
        <KpiCard
          label="Taux hebdomadaire"
          value={summary.completion_rate == null ? "—" : `${summary.completion_rate.toFixed(1)} %`}
          icon={Percent}
          tone="success"
        />
      </div>

      <FilterBar filters={activeFilters} labels={FILTER_LABELS} onRemove={removeFilter} onReset={resetFilters} collapsible>
        <label>
          Recherche
          <input
            value={filters.search}
            onChange={(event) => setFilters((current) => ({ ...current, search: event.target.value, offset: 0 }))}
            placeholder="Contrat, client, DAO"
            aria-label="Recherche dans le planning hebdomadaire"
          />
        </label>
        <label>
          Priorité
          <select value={filters.priority} onChange={(event) => setFilters((current) => ({ ...current, priority: event.target.value, offset: 0 }))}>
            <option value="">Toutes</option>
            <option value="P1,P2">P1 + P2</option>
            {[1, 2, 3, 4, 5].map((number) => <option key={number} value={`P${number}`}>{`P${number}`}</option>)}
          </select>
        </label>
        <label>
          PAR
          <select value={filters.par_level} onChange={(event) => setFilters((current) => ({ ...current, par_level: event.target.value, offset: 0 }))}>
            <option value="">Tous</option>
            <option value="PAR30+">PAR30 et plus</option>
            {PAR_LEVELS.map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label>
          Statut
          <select value={filters.status} onChange={(event) => setFilters((current) => ({ ...current, status: event.target.value, offset: 0 }))}>
            <option value="">Tous</option>
            {["TODO", "IN_PROGRESS", "DONE", "REGULARIZED"].map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label>
          Signal
          <input
            value={filters.signal}
            onChange={(event) => setFilters((current) => ({ ...current, signal: event.target.value, offset: 0 }))}
            placeholder="Code signal exact"
          />
        </label>
      </FilterBar>

      <DataTable
        columns={columns}
        rows={rows}
        rowKey="id"
        loading={query.loading}
        refreshing={query.refreshing}
        error={query.error}
        ariaLabel="Planning de la semaine"
        storageKey="weekly-planning"
        pagination={{
          page: Math.floor((filters.offset || 0) / (filters.limit || 50)),
          pageSize: filters.limit || 50,
          total,
          onPage: (page) => setFilters((current) => ({ ...current, offset: page * (current.limit || 50) })),
          onPageSize: (size) => setFilters((current) => ({ ...current, limit: size, offset: 0 })),
        }}
        onRowClick={(row) => onOpen(row, { rows, index: rows.findIndex((item) => item.id === row.id) })}
        emptyTitle="Aucun dossier ne correspond à ces filtres"
        emptyMessage="Modifiez la recherche ou réinitialisez les filtres pour élargir le périmètre."
        emptyActionLabel="Réinitialiser les filtres"
        onEmptyAction={resetFilters}
        skeletonRows={12}
      />

      <article className="planning-panel">
        <SectionHeader
          eyebrow="VIGILANCE"
          title="Nouveaux risques de la semaine"
          description="Dossiers détectés après la génération du planning et conservés hors planning initial."
          caption={`${data.new_risks?.length || 0} dossier(s)`}
        />
        {data.new_risks?.length ? (
          <ul className="planning-risk-list">
            {data.new_risks.map((risk) => (
              <li key={risk.id}>
                <span className="planning-risk-icon" aria-hidden="true"><AlertTriangle size={16} /></span>
                <div>
                  <strong>{risk.contract_no} · {risk.client_name || risk.client_id || "Client non renseigné"}</strong>
                  <span>{risk.agent_name}</span>
                </div>
                <PriorityBadge value={risk.priority} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="planning-muted">Aucun nouveau risque.</p>
        )}
      </article>
    </div>
  );
}
