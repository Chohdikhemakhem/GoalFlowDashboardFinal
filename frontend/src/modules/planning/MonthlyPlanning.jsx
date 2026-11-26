import { useCallback, useMemo, useState } from "react";
import { CalendarCheck2, CalendarPlus, CalendarRange, CheckCircle2, Download, FileWarning, ListTodo } from "lucide-react";
import { api as defaultApi } from "../../api";
import PriorityBadge from "./components/PriorityBadge";
import { EvolutionValue, StatusBadge } from "./components/ui/KpiCard";
import KpiCard from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import FilterBar from "./components/ui/FilterBar";
import PageHeader from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";
import usePlanningQuery, { useDebouncedValue } from "./hooks/usePlanningQuery";

const PAR_LEVELS = ["PREVENTIF", "EARLY_WARNING", "EARLY_PAR", "PAR30", "PAR60", "PAR90", "PAR120", "PAR180", "PAR365+"];

const day = (value) => (value
  ? new Date(`${value}T00:00:00Z`).toLocaleDateString("fr-FR", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "UTC" })
  : "—");

const FILTER_LABELS = {
  half: (value) => value === "FIRST" ? "1–15" : "16–fin du mois",
  priority: () => "Priorité",
  par_level: () => "Tranche PAR",
  status: () => "Statut",
  signal: () => "Signal",
  search: () => "Recherche",
};

export default function MonthlyPlanning({ api: apiProp, month, user, money, initialFilters = {}, onOpen, notify }) {
  const client = apiProp || defaultApi;
  const [view, setView] = useState("todo");
  const [filters, setFilters] = useState(() => ({
    half: "",
    priority: "",
    par_level: "",
    signal: "",
    status: "",
    search: "",
    limit: 50,
    offset: 0,
    ...initialFilters,
  }));
  const [exporting, setExporting] = useState(false);
  const [selectingId, setSelectingId] = useState(null);
  const debouncedSearch = useDebouncedValue(filters.search || "", 300);

  const queryParams = useMemo(() => Object.fromEntries(Object.entries({
    month,
    half: filters.half,
    view,
    priority: filters.priority,
    par_level: filters.par_level,
    signal: filters.signal,
    status: filters.status,
    search: debouncedSearch,
    limit: filters.limit || 50,
    offset: filters.offset || 0,
  }).filter(([, value]) => value !== "" && value != null)), [month, view, filters, debouncedSearch]);

  const query = usePlanningQuery(
    useCallback((params, signal) => client.planningCurrentMonth(params, { signal }), [client]),
    queryParams,
  );
  const data = query.data;
  const rows = data?.items || [];
  const total = data?.total || 0;
  const summary = data?.summary || {};

  const selectForWeek = useCallback(async (row) => {
    setSelectingId(row.id);
    try {
      const response = await client.selectPlanningMonthItem({ planning_item_id: row.id, month: data?.month || month });
      notify(response.already_selected ? "Cette action est déjà dans la semaine actuelle." : "Action ajoutée à la semaine actuelle.", "success");
      query.refresh();
    } catch (error) {
      notify(error.message || "La sélection hebdomadaire a échoué.", "error");
    } finally {
      setSelectingId(null);
    }
  }, [client, data?.month, month, notify, query]);

  const columns = useMemo(() => [
    {
      key: "priority_planned",
      label: "Priorité",
      width: 110,
      pinned: true,
      render: (value) => <PriorityBadge value={value} />,
    },
    {
      key: "expected_visit_type",
      label: "Visite attendue",
      width: 210,
      render: (value, row) => value === "POST_DISBURSEMENT" ? (
        <span style={{ display: "grid", gap: 4 }}>
          <strong>VISITE POST DÉCAISSEMENT</strong>
          <span className="planning-warning">Priorité 1 — Critique</span>
          <span className="planning-muted">Date cible : {day(row.expected_visit_due_date)}</span>
          <span className="planning-muted">Décaissement : {day(row.expected_visit_disbursement_date)}</span>
        </span>
      ) : "—",
    },
    { key: "contract_no", label: "Contrat", width: 150, pinned: true, copyable: true },
    { key: "payment_details", label: "Paiements", width: 120, alwaysVisible: true, render: (value, row) => <PaymentDetailsButton contractNo={row.contract_no} className="planning-button secondary">Paiements</PaymentDetailsButton> },
    { key: "client_name", label: "Client", width: 200, render: (value, row) => value || row.client_id || "Client non renseigné" },
    { key: "agent_name", label: "GP / agence", width: 220, render: (value, row) => `${value || "—"} · ${row.agency_name || "—"}` },
    { key: "current_dpd", label: "DPD", width: 90, align: "right" },
    { key: "current_glp", label: "GLP (DT)", width: 140, align: "right", render: (value) => money(value) },
    {
      key: "latest_glp",
      label: "Référence → dernier MCR",
      width: 240,
      render: (value, row) => <EvolutionValue evolution={row.comparison?.glp} formatValue={(amount) => `${money(amount)} DT`} />,
    },
    { key: "current_par_level", label: "PAR courant", width: 140, render: (value) => value || "Donnée absente" },
    { key: "recommended_action", label: "Action recommandée", minWidth: 230, render: (value) => value || "—" },
    {
      key: "realization_state",
      label: "Réalisation du mois",
      width: 175,
      render: (value, row) => (
        <span className="planning-realization-state">
          <StatusBadge value={value === "PARTIAL" ? "IN_PROGRESS" : value} />
          <span>{value === "PARTIAL" ? "Partiellement réalisée" : value === "DONE" ? "Entièrement réalisée" : "Aucune réalisation"}</span>
          {row.action_count > 0 && <small>{row.action_count} action(s) enregistrée(s)</small>}
        </span>
      ),
    },
    {
      key: "actions",
      label: "Actions",
      width: user?.role === "portfolio_manager" ? 270 : 110,
      alwaysVisible: true,
      render: (value, row) => (
        <span className="planning-month-row-actions">
          {user?.role === "portfolio_manager" && (
            <button
              type="button"
              className="planning-button secondary"
              disabled={row.selected_for_current_week || selectingId === row.id || row.realization_state === "DONE"}
              onClick={(event) => { event.stopPropagation(); selectForWeek(row); }}
            >
              {row.selected_for_current_week ? <><CalendarCheck2 size={14} />Dans ma semaine</> : <><CalendarPlus size={14} />Ajouter à ma semaine</>}
            </button>
          )}
          <button
            type="button"
            className="planning-button secondary"
            onClick={(event) => {
              event.stopPropagation();
              onOpen?.(row, { rows, index: rows.findIndex((item) => item.id === row.id) });
            }}
          >
            Ouvrir
          </button>
        </span>
      ),
    },
  ], [money, onOpen, rows, selectForWeek, selectingId, user?.role, view]);

  const activeFilters = Object.fromEntries(Object.entries(filters)
    .filter(([key, value]) => !["limit", "offset"].includes(key) && value !== "" && value != null));
  const resetFilters = () => setFilters((current) => ({ ...current, half: "", priority: "", par_level: "", signal: "", status: "", search: "", offset: 0 }));
  const removeFilter = (key) => setFilters((current) => ({ ...current, [key]: "", offset: 0 }));

  async function handleExport() {
    setExporting(true);
    try {
      const params = Object.fromEntries(Object.entries({
        month, half: filters.half, view, priority: filters.priority, par_level: filters.par_level,
        signal: filters.signal, status: filters.status, search: debouncedSearch,
      }).filter(([, value]) => value !== "" && value != null));
      const { blob, filename } = await client.downloadPlanningMonth(params);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename || "planning_mois.xlsx";
      anchor.click();
      URL.revokeObjectURL(url);
      notify("Export mensuel téléchargé.", "success");
    } catch (error) {
      notify("Échec de l'export mensuel.", "error");
    } finally {
      setExporting(false);
    }
  }

  if (query.loading && !data) {
    return <div className="planning-stack"><TopProgress active label="Chargement du planning mensuel" /><div className="planning-skeleton planning-skeleton-panel" /></div>;
  }
  if (query.error && !data) {
    return (
      <div className="planning-state-block is-error" role="alert">
        <FileWarning size={22} /><h3>Vue Global indisponible</h3><p>{query.error.message}</p>
        <button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
      </div>
    );
  }

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing} label="Rafraîchissement du planning mensuel" />
      <PageHeader
        eyebrow="PLANNING OPÉRATIONNEL"
        title="Vue Global"
        description="Organisez les actions mensuelles puis sélectionnez celles à exécuter pendant la semaine actuelle."
        icon={CalendarRange}
        meta={<>
          <span className="pl-badge pl-badge--info"><CalendarCheck2 size={14} />{day(data?.month_start)} → {day(data?.month_end)}</span>
          <span className="pl-badge pl-badge--success">MCR de référence : {day(data?.snapshot_date)}</span>
        </>}
        actions={<button type="button" className="planning-button secondary" onClick={handleExport} disabled={exporting}><Download size={14} />{exporting ? "Export…" : "Exporter ce mois"}</button>}
      />

      <div className="planning-kpi-grid">
        <KpiCard label="Actions à faire" value={summary.todo ?? 0} icon={ListTodo} tone="info" />
        <KpiCard label="Avec réalisation" value={summary.with_actions ?? 0} icon={CalendarCheck2} tone="success" />
        <KpiCard label="Partiellement réalisées" value={summary.partial ?? 0} icon={CalendarRange} tone="warning" />
        <KpiCard label="Entièrement réalisées" value={summary.done ?? 0} icon={CheckCircle2} tone="success" />
      </div>

      <div className="planning-month-view-switcher" role="tablist" aria-label="Catégorie des actions du mois">
        <button type="button" role="tab" aria-selected={view === "todo"} className={view === "todo" ? "active" : ""} onClick={() => { setView("todo"); setFilters((current) => ({ ...current, status: "", offset: 0 })); }}>
          Actions à faire <span>{summary.todo ?? 0}</span>
        </button>
        <button type="button" role="tab" aria-selected={view === "with_actions"} className={view === "with_actions" ? "active" : ""} onClick={() => { setView("with_actions"); setFilters((current) => ({ ...current, status: "", offset: 0 })); }}>
          Actions avec au moins une réalisation <span>{summary.with_actions ?? 0}</span>
        </button>
      </div>

      <FilterBar filters={activeFilters} labels={FILTER_LABELS} onRemove={removeFilter} onReset={resetFilters} collapsible>
        <label>Période du mois<select value={filters.half} onChange={(event) => setFilters((current) => ({ ...current, half: event.target.value, offset: 0 }))}><option value="">Mois complet</option><option value="FIRST">Du 1 au 15</option><option value="SECOND">Du 16 à la fin du mois</option></select></label>
        <label>Recherche<input value={filters.search} onChange={(event) => setFilters((current) => ({ ...current, search: event.target.value, offset: 0 }))} placeholder="Contrat, client, GP" /></label>
        <label>Priorité<select value={filters.priority} onChange={(event) => setFilters((current) => ({ ...current, priority: event.target.value, offset: 0 }))}><option value="">Toutes</option><option value="P1,P2">P1 + P2</option>{[1, 2, 3, 4, 5].map((number) => <option key={number} value={`P${number}`}>{`P${number}`}</option>)}</select></label>
        <label>PAR<select value={filters.par_level} onChange={(event) => setFilters((current) => ({ ...current, par_level: event.target.value, offset: 0 }))}><option value="">Tous</option><option value="PAR30+">PAR30 et plus</option>{PAR_LEVELS.map((value) => <option key={value}>{value}</option>)}</select></label>
        <label>Statut<select value={filters.status} onChange={(event) => setFilters((current) => ({ ...current, status: event.target.value, offset: 0 }))}><option value="">Tous</option>{view === "todo" ? <option value="TODO">À faire</option> : <><option value="IN_PROGRESS">Partiel</option><option value="DONE">Réalisé</option></>}</select></label>
        <label>Signal<input value={filters.signal} onChange={(event) => setFilters((current) => ({ ...current, signal: event.target.value, offset: 0 }))} placeholder="Code signal exact" /></label>
      </FilterBar>

      <DataTable
        columns={columns} rows={rows} rowKey="id" loading={query.loading} refreshing={query.refreshing}
        ariaLabel="Vue Global" storageKey="monthly-planning"
        pagination={{
          page: Math.floor((filters.offset || 0) / (filters.limit || 50)), pageSize: filters.limit || 50, total,
          onPage: (page) => setFilters((current) => ({ ...current, offset: page * (current.limit || 50) })),
          onPageSize: (size) => setFilters((current) => ({ ...current, limit: size, offset: 0 })),
        }}
        onRowClick={(row) => onOpen(row, { rows, index: rows.findIndex((item) => item.id === row.id) })}
        emptyTitle={data?.snapshot_date ? "Aucune action ne correspond à cette vue" : "Aucun planning disponible pour ce mois"}
        emptyMessage={data?.snapshot_date ? "Modifiez les filtres ou changez de catégorie." : "Le planning sera disponible après un import MCR valide pour ce mois."}
        emptyActionLabel={data?.snapshot_date ? "Réinitialiser les filtres" : undefined}
        onEmptyAction={data?.snapshot_date ? resetFilters : undefined}
        skeletonRows={12}
      />
    </div>
  );
}
