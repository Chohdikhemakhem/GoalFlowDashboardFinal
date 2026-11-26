import { useMemo, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import ChartViewport from "../../components/ChartViewport";
import {
  CircleDollarSign as MoneyIcon,
  CreditCard,
  CircleAlert,
  ShieldAlert,
  UsersRound,
} from "lucide-react";
import KpiCard, { EvolutionValue } from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import EmptyState from "./components/ui/EmptyState";
import PriorityBadge from "./components/PriorityBadge";

const COLORS = ["#dc2626", "#ea580c", "#eab308", "#2563eb", "#16a34a"];
const PAR_BANDS = ["PAR30", "PAR60", "PAR90", "PAR120", "PAR180", "PAR365+"];
const PAR_COLORS = {
  PAR30: "#d97706",
  PAR60: "#ea580c",
  PAR90: "#dc2626",
  PAR120: "#b91c1c",
  PAR180: "#991b1b",
  "PAR365+": "#7f1d1d",
};

function AccessibleChartData({ label, headers, rows }) {
  if (!rows.length) return null;
  return (
    <details className="planning-chart-data">
      <summary>Voir les données du graphique</summary>
      <div className="table-scroll planning-table-wrap">
        <table className="planning-table">
          <caption className="planning-visually-hidden">{label}</caption>
          <thead><tr>{headers.map((header) => <th key={header}>{header}</th>)}</tr></thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={`${label}-${index}`}>{row.map((value, column) => <td key={`${label}-${index}-${column}`}>{value ?? "—"}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

function amount(value, money) {
  return value == null ? "—" : `${money(value)} DT`;
}

function number(value, formatNumber) {
  return value == null ? "—" : formatNumber(value);
}

export function PlanningDashboardPortfolio({
  data,
  money,
  formatNumber,
  onPriority,
  onPar,
  onAllItems,
  onNavigateImport,
  canImport,
  portfolioManager = false,
  comparison,
  remaining,
}) {
  if (!data?.snapshot_date) {
    return <div className="planning-empty">Aucun planning disponible — importez un MCR dans Importation.</div>;
  }
  const kpis = data.kpis || {};

  return (
    <>
      <section className="planning-panel planning-dashboard-panel" aria-labelledby="planning-portfolio-title">
        <div className="planning-section-heading">
          <div><span className="planning-eyebrow">VUE D’ENSEMBLE</span><h3 id="planning-portfolio-title">Portefeuille</h3></div>
          <span className="planning-section-caption">{number(kpis.credits, formatNumber)} crédits suivis</span>
        </div>
        <div className="planning-kpi-grid planning-dashboard-kpi-grid">
          <KpiCard
            label="Nombre de crédits"
            value={number(kpis.credits, formatNumber)}
            icon={CreditCard}
            evolution={comparison?.metrics?.credits}
            formatEvolutionValue={formatNumber}
            onClick={() => onAllItems({})}
            destinationLabel="Voir les dossiers"
          />
          <KpiCard
            label="GLP total"
            value={amount(kpis.glp, money)}
            icon={MoneyIcon}
            evolution={comparison?.metrics?.glp}
            formatEvolutionValue={(value) => `${money(value)} DT`}
            onClick={() => onAllItems({})}
            destinationLabel="Voir les dossiers"
          />
          <KpiCard
            label="GLP à risque · PAR30+"
            value={amount(kpis.glp_at_risk, money)}
            detail={`${number(kpis.glp_at_risk_count, formatNumber)} dossiers`}
            icon={ShieldAlert}
            tone="danger"
            evolution={comparison?.metrics?.at_risk_glp}
            formatEvolutionValue={(value) => `${money(value)} DT`}
            evolutionDirection="lower"
            onClick={() => onPar("PAR30+")}
            destinationLabel="Voir les dossiers"
          />
          <KpiCard
            label="Clients à risque · PAR30+"
            value={number(comparison?.metrics?.at_risk_clients?.reference, formatNumber)}
            icon={UsersRound}
            tone="warning"
            evolution={comparison?.metrics?.at_risk_clients}
            formatEvolutionValue={formatNumber}
            evolutionDirection="lower"
          />
          <KpiCard
            label="Restants"
            value={remaining == null ? "—" : number(remaining, formatNumber)}
            icon={CircleAlert}
            tone="warning"
            onClick={() => onAllItems({})}
            destinationLabel="Voir les dossiers"
          />
        </div>
        <div className="planning-quality-panel">
          <div className="planning-quality-heading">
            <div><span className="planning-eyebrow">RETARDS DE PAIEMENT</span><h4>Qualité du portefeuille</h4></div>
            <span>Montant et part du GLP total</span>
          </div>
          <div className="planning-quality-grid">
            {PAR_BANDS.map((band) => {
              const key = band.toLowerCase().replace("+", "plus");
              const share = kpis[`${key}_pct`];
              const shareText = share == null ? "—" : `${Number(share).toFixed(1)} %`;
              return (
                <KpiCard
                  key={band}
                  label={band}
                  value={amount(kpis[`${key}_glp`], money)}
                  detail={`${shareText} du portefeuille · ${number(kpis[`${key}_count`], formatNumber)} dossiers`}
                  tone="par"
                  evolution={comparison?.metrics?.[`${key}_glp`]}
                  formatEvolutionValue={(value) => `${money(value)} DT`}
                  evolutionDirection="lower"
                  valueTitle={kpis[`${key}_glp`] == null ? "Donnée non disponible" : `${money(kpis[`${key}_glp`])} DT`}
                  detailTitle={share == null ? "Donnée non disponible" : undefined}
                  onClick={() => onPar(band)}
                  destinationLabel="Voir"
                />
              );
            })}
          </div>
        </div>
      </section>

    </>
  );
}

export function PlanningDashboardCharts({ data, money, formatNumber, onPriority, onPar }) {
  const priorities = data?.priorities || [];
  const parDistribution = data?.par_distribution || [];

  return (
    <section className="planning-dashboard-charts" aria-label="Graphiques du portefeuille">
      <article className="planning-panel planning-chart-panel">
        <div className="planning-section-heading">
          <div><span className="planning-eyebrow">QUALITÉ DES DOSSIERS</span><h3>Répartition des priorités</h3></div>
        </div>
        {priorities.length ? (
          <>
            <ChartViewport className="planning-chart" role="img" aria-label="Répartition des crédits par niveau de priorité">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={priorities}
                    dataKey="count"
                    nameKey="priority"
                    innerRadius={56}
                    outerRadius={91}
                    paddingAngle={2}
                    onClick={(entry) => entry?.priority && onPriority(entry.priority)}
                  >
                    {priorities.map((entry, index) => (
                      <Cell key={entry.priority} fill={COLORS[index % COLORS.length]} style={{ cursor: "pointer" }} />
                    ))}
                  </Pie>
                  <Tooltip formatter={(value) => `${formatNumber(value)} dossiers`} />
                </PieChart>
              </ResponsiveContainer>
            </ChartViewport>
            <div className="planning-legend">
              {priorities.map((entry, index) => (
                <button
                  type="button"
                  key={entry.priority}
                  onClick={() => onPriority(entry.priority)}
                  aria-label={`Filtrer sur ${entry.priority} : ${formatNumber(entry.count)} dossiers`}
                >
                  <span className="planning-chart-swatch" style={{ backgroundColor: COLORS[index % COLORS.length] }} aria-hidden="true" />
                  <PriorityBadge value={entry.priority} /> {formatNumber(entry.count)}
                  {data?.comparison?.metrics?.[entry.priority.toLowerCase()] && (
                    <span className="planning-chart-delta">
                      Δ {data.comparison.metrics[entry.priority.toLowerCase()].delta == null
                        ? "—"
                        : `${Number(data.comparison.metrics[entry.priority.toLowerCase()].delta) > 0 ? "+" : ""}${formatNumber(data.comparison.metrics[entry.priority.toLowerCase()].delta)}`}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <AccessibleChartData
              label="Répartition des priorités"
              headers={["Priorité", "Nombre de dossiers"]}
              rows={priorities.map((entry) => [entry.priority, formatNumber(entry.count)])}
            />
          </>
        ) : <EmptyState title="Aucune priorité à afficher" compact />}
      </article>

      <article className="planning-panel planning-chart-panel">
        <div className="planning-section-heading">
          <div><span className="planning-eyebrow">ENCOURS PAR ANCIENNETÉ</span><h3>GLP par tranche PAR</h3></div>
        </div>
        {parDistribution.length ? (
          <>
            <ChartViewport className="planning-chart" role="img" aria-label="Montant du GLP par tranche d’ancienneté PAR">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={parDistribution} margin={{ top: 8, right: 8, bottom: 2, left: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="par_level" tickLine={false} axisLine={false} />
                  <YAxis tickLine={false} axisLine={false} width={58} tickFormatter={(value) => formatNumber(value)} />
                  <Tooltip formatter={(value) => amount(value, money)} />
                  <Bar
                    dataKey="glp"
                    name="GLP"
                    radius={[5, 5, 0, 0]}
                    onClick={(entry) => {
                      const band = entry?.payload?.par_level || entry?.par_level;
                      if (band) onPar(band);
                    }}
                    style={{ cursor: "pointer" }}
                  >
                    {parDistribution.map((entry) => (
                      <Cell key={entry.par_level} fill={PAR_COLORS[entry.par_level] || "#d97706"} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </ChartViewport>
            <div className="planning-legend">
              {parDistribution.map((entry) => (
                <button
                  type="button"
                  key={entry.par_level}
                  onClick={() => onPar(entry.par_level)}
                  aria-label={`Filtrer sur ${entry.par_level} : ${amount(entry.glp, money)}`}
                >
                  <span className="planning-chart-swatch" style={{ backgroundColor: PAR_COLORS[entry.par_level] || "#d97706" }} aria-hidden="true" />
                  {entry.par_level} · {amount(entry.glp, money)}
                  {data?.comparison?.metrics?.[`${entry.par_level.toLowerCase().replace("+", "plus")}_glp`] && (
                    <span className="planning-chart-delta">
                      Δ {data.comparison.metrics[`${entry.par_level.toLowerCase().replace("+", "plus")}_glp`].delta == null
                        ? "—"
                        : `${Number(data.comparison.metrics[`${entry.par_level.toLowerCase().replace("+", "plus")}_glp`].delta) > 0 ? "+" : ""}${amount(data.comparison.metrics[`${entry.par_level.toLowerCase().replace("+", "plus")}_glp`].delta, money)}`}
                    </span>
                  )}
                </button>
              ))}
            </div>
            <AccessibleChartData
              label="GLP par tranche PAR"
              headers={["Tranche", "GLP"]}
              rows={parDistribution.map((entry) => [entry.par_level, amount(entry.glp, money)])}
            />
          </>
        ) : <EmptyState title="Aucune donnée PAR" compact />}
      </article>

    </section>
  );
}

export function PlanningDashboardDaoTable({ data, money, formatNumber, onDao }) {
  const [sortKey, setSortKey] = useState("par30");
  const [sortDirection, setSortDirection] = useState("desc");
  const rows = useMemo(() => {
    const result = [...(data?.dao || [])];
    if (!sortKey) return result;
    return result.sort((left, right) => {
      const a = left[sortKey];
      const b = right[sortKey];
      const comparison = ["credits", "glp", "par30", "par60", "par90", "p1", "p2", "p3"].includes(sortKey)
        ? Number(a || 0) - Number(b || 0)
        : String(a ?? "").localeCompare(String(b ?? ""), "fr");
      return sortDirection === "asc" ? comparison : -comparison;
    });
  }, [data?.dao, sortKey, sortDirection]);

  const maxima = useMemo(() => ({
    glp: Math.max(0, ...rows.map((row) => Number(row.glp) || 0)),
    par30: Math.max(0, ...rows.map((row) => Number(row.par30) || 0)),
    par60: Math.max(0, ...rows.map((row) => Number(row.par60) || 0)),
    par90: Math.max(0, ...rows.map((row) => Number(row.par90) || 0)),
  }), [rows]);
  const daoComparison = data?.comparison?.by_dao || [];
  const barCell = (key, value) => {
    if (value == null) return "—";
    const width = maxima[key] ? Math.min(100, (Number(value) / maxima[key]) * 100) : 0;
    return (
      <span className={`planning-data-bar-cell is-${key}`}>
        <span className="planning-data-bar-track" aria-hidden="true"><span style={{ width: `${width}%` }} /></span>
        <span>{amount(value, money)}</span>
      </span>
    );
  };

  const columns = [
    {
      key: "dao",
      label: "DAO",
      width: 200,
      pinned: true,
      sortable: true,
      render: (value, row) => (
        <button type="button" className="planning-link" onClick={(event) => { event.stopPropagation(); onDao(row.dao); }}>
          {value || "—"}
        </button>
      ),
    },
    { key: "agency", label: "Agence", width: 190, sortable: true },
    { key: "credits", label: "Crédits", width: 100, align: "right", sortable: true, render: (value) => number(value, formatNumber) },
    { key: "glp", label: "GLP", width: 160, align: "right", sortable: true, render: (value) => barCell("glp", value) },
    {
      key: "comparison_glp",
      label: "GLP · référence → actuel",
      width: 245,
      render: (value, row) => {
        const comparison = daoComparison.find((entry) => entry.dao === row.dao && entry.agency === row.agency);
        return (
          <EvolutionValue
            evolution={comparison?.metrics?.glp}
            formatValue={(amountValue) => `${money(amountValue)} DT`}
          />
        );
      },
    },
    {
      key: "comparison_credits",
      label: "Crédits · référence → actuel",
      width: 220,
      render: (value, row) => {
        const comparison = daoComparison.find((entry) => entry.dao === row.dao && entry.agency === row.agency);
        return <EvolutionValue evolution={comparison?.metrics?.credits} formatValue={formatNumber} />;
      },
    },
    {
      key: "comparison_risk",
      label: "PAR30+ · référence → actuel",
      width: 245,
      render: (value, row) => {
        const comparison = daoComparison.find((entry) => entry.dao === row.dao && entry.agency === row.agency);
        return (
          <EvolutionValue
            evolution={comparison?.metrics?.at_risk_glp}
            formatValue={(amountValue) => `${money(amountValue)} DT`}
            direction="lower"
          />
        );
      },
    },
    { key: "par30", label: "PAR30", width: 160, align: "right", sortable: true, render: (value) => barCell("par30", value) },
    { key: "par60", label: "PAR60", width: 160, align: "right", sortable: true, render: (value) => barCell("par60", value) },
    { key: "par90", label: "PAR90", width: 160, align: "right", sortable: true, render: (value) => barCell("par90", value) },
    { key: "p1", label: "P1", width: 90, align: "right", sortable: true, render: (value) => value == null ? "—" : <span className="planning-priority-count"><PriorityBadge value="P1" />{formatNumber(value)}</span> },
    { key: "p2", label: "P2", width: 90, align: "right", sortable: true, render: (value) => value == null ? "—" : <span className="planning-priority-count"><PriorityBadge value="P2" />{formatNumber(value)}</span> },
    { key: "p3", label: "P3", width: 90, align: "right", sortable: true, render: (value) => value == null ? "—" : <span className="planning-priority-count"><PriorityBadge value="P3" />{formatNumber(value)}</span> },
  ];

  function changeSort(key) {
    if (key == null) {
      setSortKey(null);
      return;
    }
    if (key === sortKey) {
      setSortDirection((current) => current === "asc" ? "desc" : "asc");
      return;
    }
    setSortKey(key);
    setSortDirection("asc");
  }

  return (
    <article className="planning-panel planning-dashboard-panel planning-risk-table-panel">
      <div className="planning-section-heading">
        <div><span className="planning-eyebrow">VIGILANCE PORTEFEUILLE</span><h3>Risque par DAO</h3></div>
        <span className="planning-section-caption">{rows.length} DAO</span>
      </div>
      <DataTable
        columns={columns}
        rows={rows}
        rowKey={(row) => `${row.dao}-${row.agency}`}
        ariaLabel="Risque par DAO"
        storageKey="dashboard-dao-risk"
        onRowClick={(row) => onDao(row.dao)}
        sort={{ key: sortKey, dir: sortDirection, onChange: changeSort }}
        height="min(440px, 55vh)"
        emptyTitle="Aucune donnée DAO"
        emptyMessage="Aucune donnée de risque par DAO pour cette semaine."
      />
    </article>
  );
}

export default function PlanningDashboard({ portfolioManager = false, ...props }) {
  return (
    <div className="planning-stack">
      <PlanningDashboardPortfolio {...props} portfolioManager={portfolioManager} />
      <PlanningDashboardCharts {...props} />
      {!portfolioManager && <PlanningDashboardDaoTable {...props} />}
    </div>
  );
}
