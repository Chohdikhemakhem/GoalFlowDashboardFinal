import { useCallback, useEffect, useMemo, useState } from "react";
import { api as defaultApi } from "../../api";
import {
  PlanningDashboardCharts,
  PlanningDashboardDaoTable,
  PlanningDashboardPortfolio,
} from "./PlanningDashboard";
import { AlertTriangle, CalendarClock, CheckCircle2, Percent } from "lucide-react";
import KpiCard from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import FilterBar from "./components/ui/FilterBar";
import { SectionHeader } from "./components/ui/PageHeader";
import ErrorState from "./components/ui/ErrorState";
import TopProgress from "./components/ui/TopProgress";
import Skeleton, { SkeletonKpiGrid } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

function RateCell({ value, label }) {
  if (value == null) return <span title="Donnée non disponible">—</span>;
  const rate = Number(value);
  const boundedRate = Math.min(100, Math.max(0, rate));
  return (
    <span className="planning-rate-cell" aria-label={`${label} : ${rate.toFixed(1)} %`}>
      <span className="planning-rate-track" aria-hidden="true"><span style={{ width: `${boundedRate}%` }} /></span>
      <strong>{rate.toFixed(1)} %</strong>
    </span>
  );
}

function DashboardSkeleton() {
  return (
    <div className="planning-stack planning-dashboard-skeleton" aria-busy="true" aria-label="Chargement du tableau de bord">
      <section className="planning-panel">
        <Skeleton className="planning-skeleton-block" style={{ width: "34%", height: 13 }} />
        <SkeletonKpiGrid count={4} />
      </section>
      <section className="planning-panel">
        <Skeleton className="planning-skeleton-block" style={{ width: "48%", height: 18, marginBottom: 14 }} />
        <Skeleton className="planning-skeleton-chart" style={{ height: 180 }} />
      </section>
    </div>
  );
}

function OverviewKpis({ summary }) {
  // `remaining` is the existing planning definition: eligible dossiers
  // planned minus dossiers treated. Keep it unchanged for this KPI.
  const remaining = summary.remaining;
  return (
    <section className="planning-overview-kpis" aria-labelledby="planning-overview-title">
      <div className="planning-section-heading">
        <div>
          <span className="planning-eyebrow">VUE D’ENSEMBLE</span>
          <h2 id="planning-overview-title">Activité de la semaine</h2>
        </div>
        <span className="planning-section-caption">Indicateurs opérationnels</span>
      </div>
      <div className="planning-kpi-grid planning-overview-kpi-grid">
        <KpiCard label="Missions à réaliser" value={remaining ?? "—"} icon={CalendarClock} tone="info" />
        <KpiCard label="Missions en retard" value={summary.overdue ?? "—"} icon={AlertTriangle} tone="danger" />
        <KpiCard label="Missions réalisées" value={summary.treated ?? "—"} icon={CheckCircle2} tone="success" />
        <KpiCard
          label="Taux de réalisation"
          value={summary.completion_rate == null ? "—" : `${Number(summary.completion_rate).toFixed(1)} %`}
          icon={Percent}
          tone="success"
        />
      </div>
    </section>
  );
}

export default function WeeklyDashboardSummary({
  api: apiProp,
  weekStart,
  notify,
  money,
  formatNumber,
  onOpenWeek,
  onOpenDao,
  onNavigateImport,
  canImport,
  portfolioManager = false,
  onCurrentMcrStatus,
  compactOverview = false,
}) {
  const [teamSearch, setTeamSearch] = useState("");
  const [teamAgency, setTeamAgency] = useState("");
  const client = apiProp || defaultApi;
  const queryParams = useMemo(() => (weekStart ? { week_start: weekStart } : {}), [weekStart]);

  const weekQuery = usePlanningQuery(
    useCallback((params, signal) => client.planningCurrentWeek({ ...params, summary_only: true }, { signal }), [client]),
    queryParams,
  );
  const teamQuery = usePlanningQuery(
    useCallback((params, signal) => client.planningCalendarTeam(params, { signal }), [client]),
    queryParams,
  );
  const week = weekQuery.data?.week;
  const dashboardParams = useMemo(
    () => (week ? { week_start: week.week_start } : {}),
    [week?.week_start],
  );
  const dashboardQuery = usePlanningQuery(
    useCallback((params, signal) => client.planningDashboard(params, { signal }), [client]),
    dashboardParams,
    { enabled: Boolean(week) },
  );

  const summary = weekQuery.data?.summary || {};
  const team = teamQuery.data?.agents || [];
  const teamAgencies = useMemo(
    () => [...new Set(team.map((row) => row.agency_name).filter(Boolean))].sort((a, b) => a.localeCompare(b, "fr")),
    [team],
  );
  const visibleTeam = useMemo(() => {
    const needle = teamSearch.trim().toLocaleLowerCase("fr");
    return team.filter((row) => {
      const matchesSearch = !needle || String(row.agent_name || "").toLocaleLowerCase("fr").includes(needle);
      const matchesAgency = !teamAgency || row.agency_name === teamAgency;
      return matchesSearch && matchesAgency;
    });
  }, [team, teamAgency, teamSearch]);
  useEffect(() => {
    onCurrentMcrStatus?.({
      date: weekQuery.loading ? "" : (weekQuery.data?.current_mcr?.snapshot_date || ""),
      loading: weekQuery.loading,
    });
  }, [onCurrentMcrStatus, weekQuery.data?.current_mcr?.snapshot_date, weekQuery.loading]);

  const columns = [
    { key: "agent_name", label: "DAO", width: 200, pinned: true },
    { key: "agency_name", label: "Agence", width: 220, pinned: true },
    { key: "total", label: "Dossiers du planning", width: 150, align: "right", render: (value) => value ?? "—" },
    { key: "scheduled", label: "Dossiers placés", width: 140, align: "right", render: (value) => value ?? "—" },
    { key: "treated", label: "Traités", width: 120, align: "right", render: (value) => value ?? "—" },
    {
      key: "planning_rate",
      label: "Taux de planification",
      width: 160,
      align: "right",
      tooltip: () => "Placés / dossiers du planning",
      render: (value) => <RateCell value={value} label="Taux de planification" />,
    },
    {
      key: "completion_rate",
      label: "Taux de réalisation",
      width: 160,
      align: "right",
      tooltip: () => "Traités / dossiers du planning, même sans placement",
      render: (value) => <RateCell value={value} label="Taux de réalisation" />,
    },
  ];

  const dashboardCallbacks = {
    data: dashboardQuery.data,
    comparison: dashboardQuery.data?.comparison,
    remaining: summary.remaining,
    money,
    formatNumber,
    onAllItems: () => onOpenWeek?.({}),
    onPriority: (priority) => onOpenWeek?.({ priority }),
    onPar: (par_level) => onOpenWeek?.({ par_level }),
    onDao: onOpenDao,
    onNavigateImport,
    canImport,
    portfolioManager,
  };

  return (
    <div className="planning-stack">
      <TopProgress
        active={weekQuery.refreshing || teamQuery.refreshing || dashboardQuery.refreshing}
        label="Actualisation du tableau de bord"
      />

      {((weekQuery.loading && !weekQuery.data) || (dashboardQuery.loading && !dashboardQuery.data)) && <DashboardSkeleton />}
      {dashboardQuery.error && !dashboardQuery.data && (
        <section className="planning-panel" aria-label="Portefeuille indisponible">
          <ErrorState error={dashboardQuery.error} onRetry={dashboardQuery.refresh} />
        </section>
      )}
      {dashboardQuery.error && dashboardQuery.data && (
        <section className="planning-panel" aria-label="Actualisation du portefeuille échouée">
          <ErrorState error={dashboardQuery.error} onRetry={dashboardQuery.refresh} keepDataHint />
        </section>
      )}
      {compactOverview && <OverviewKpis summary={summary} />}

      <div className="planning-overview-content">
          {dashboardQuery.data && <PlanningDashboardPortfolio {...dashboardCallbacks} />}
          {!dashboardQuery.loading && !dashboardQuery.error && !week && weekQuery.data && (
            <section className="planning-panel" role="status">
              <h2>Planning de la semaine pas encore créé</h2>
              <p>
                En attente du MCR du samedi {weekQuery.data.baseline_requested_date || "attendu"}.
              </p>
            </section>
          )}
          {weekQuery.error && !weekQuery.data && (
            <section className="planning-panel" aria-label="Avancement indisponible">
              <ErrorState error={weekQuery.error} onRetry={weekQuery.refresh} />
            </section>
          )}
          {weekQuery.error && weekQuery.data && (
            <section className="planning-panel" aria-label="Actualisation de l’avancement échouée">
              <ErrorState error={weekQuery.error} onRetry={weekQuery.refresh} keepDataHint />
            </section>
          )}
          {dashboardQuery.data && (
            <PlanningDashboardCharts
              data={dashboardQuery.data}
              money={money}
              formatNumber={formatNumber}
              onPriority={dashboardCallbacks.onPriority}
              onPar={dashboardCallbacks.onPar}
            />
          )}
          {dashboardQuery.data && !portfolioManager && (
            <PlanningDashboardDaoTable
              data={dashboardQuery.data}
              money={money}
              formatNumber={formatNumber}
              onDao={onOpenDao}
            />
          )}

          <article className="planning-panel planning-dashboard-panel planning-week-table-panel">
            <SectionHeader
              eyebrow="SUIVI OPÉRATIONNEL"
              title="Analyse DAO de la semaine"
              description="Recherchez un DAO, filtrez par agence puis ouvrez son analyse détaillée."
              caption={`${visibleTeam.length}${visibleTeam.length !== team.length ? ` / ${team.length}` : ""} DAO`}
            />
            <FilterBar
              filters={{ search: teamSearch, agency: teamAgency }}
              labels={{ search: () => "DAO", agency: () => "Agence" }}
              onRemove={(key) => key === "search" ? setTeamSearch("") : setTeamAgency("")}
              onReset={() => { setTeamSearch(""); setTeamAgency(""); }}
            >
              <label className="planning-search">
                Rechercher un DAO
                <input
                  type="search"
                  value={teamSearch}
                  onChange={(event) => setTeamSearch(event.target.value)}
                  placeholder="Nom du DAO"
                />
              </label>
              <label>
                Agence
                <select value={teamAgency} onChange={(event) => setTeamAgency(event.target.value)}>
                  <option value="">Toutes les agences</option>
                  {teamAgencies.map((agency) => <option key={agency}>{agency}</option>)}
                </select>
              </label>
            </FilterBar>
            <DataTable
              columns={columns}
              rows={visibleTeam}
              rowKey="agent_name"
              loading={teamQuery.loading && !teamQuery.data}
              refreshing={teamQuery.refreshing}
              error={teamQuery.error}
              ariaLabel="Analyse DAO de la semaine"
              storageKey="dashboard-dao"
              skeletonRows={6}
              onRowClick={(row) => onOpenDao?.(row.agent_name)}
              emptyTitle="Aucune donnée DAO"
              emptyMessage="Aucune donnée DAO pour cette semaine."
            />
          </article>
      </div>
    </div>
  );
}
