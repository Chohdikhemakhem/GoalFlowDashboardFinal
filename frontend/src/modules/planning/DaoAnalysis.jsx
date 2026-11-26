import { useCallback, useEffect, useMemo, useState } from "react";
import { UserRoundSearch } from "lucide-react";
import { api } from "../../api";
import PriorityBadge from "./components/PriorityBadge";
import KpiCard, { EvolutionValue } from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import PageHeader, { SectionHeader } from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";
import { SkeletonKpiGrid, SkeletonTable } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

export default function DaoAnalysis({ api: apiProp, selectedDao, weekStart, money, formatNumber, notify }) {
  const [dao, setDao] = useState(selectedDao || "");

  useEffect(() => { setDao(selectedDao || ""); }, [selectedDao]);

  const daoListQuery = usePlanningQuery(
    useCallback((params, signal) => api.planningDao(params, { signal }), []),
    {},
  );

  const detailParams = useMemo(() => {
    const entries = Object.entries({ dao, snapshot_date: undefined });
    return Object.fromEntries(entries.filter(([, value]) => value !== "" && value != null));
  }, [dao]);

  const detailQuery = usePlanningQuery(
    useCallback((params, signal) => (dao ? api.planningDaoDetail(dao, {}, { signal }) : Promise.resolve(null)), [dao]),
    detailParams,
    { enabled: Boolean(dao) },
  );

  const weekParams = useMemo(() => {
    const entries = Object.entries({ agent: dao, week_start: weekStart });
    return Object.fromEntries(entries.filter(([, value]) => value !== "" && value != null));
  }, [dao, weekStart]);

  const weeklyQuery = usePlanningQuery(
    useCallback((params, signal) => (dao ? api.planningCurrentWeek(params, { signal }) : Promise.resolve(null)), [dao]),
    weekParams,
    { enabled: Boolean(dao) },
  );

  const daoList = daoListQuery.data?.items || [];
  const detail = detailQuery.data;
  const weekly = weeklyQuery.data;

  const weeklyColumns = [
    { key: "priority_planned", label: "Priorité figée", width: 130, pinned: true, render: (value) => <PriorityBadge value={value} /> },
    { key: "contract_no", label: "Contrat", width: 150, pinned: true, copyable: true, render: (value, row) => `${value} à ${row.client_name || "Client non renseigné"}` },
    { key: "payment_details", label: "Paiements", width: 120, alwaysVisible: true, render: (value, row) => <PaymentDetailsButton contractNo={row.contract_no} className="planning-button secondary">Paiements</PaymentDetailsButton> },
    {
      key: "dpd",
      label: "DPD base â†’ courant",
      width: 160,
      align: "right",
      render: (value, row) => `${row.start_dpd ?? "â€”"} â†’ ${row.current_dpd ?? "â€”"}`,
    },
    {
      key: "glp",
      label: "GLP base â†’ courant (DT)",
      width: 190,
      align: "right",
      render: (value, row) => `${money(row.start_glp)} â†’ ${money(row.current_glp)}`,
    },
    {
      key: "latest_glp",
      label: "GLP référence → dernier MCR",
      width: 230,
      align: "right",
      render: (value, row) => (
        <EvolutionValue
          evolution={row.comparison?.glp}
          formatValue={(amount) => `${money(amount)} DT`}
        />
      ),
    },
    { key: "dpd_change", label: "Î”DPD", width: 100, align: "right", render: (value, row) => row.dpd_change_since_baseline ?? "â€”" },
    { key: "glp_change", label: "Î”GLP", width: 110, align: "right", render: (value, row) => row.glp_change_since_baseline ?? "â€”" },
    { key: "current_par_level", label: "PAR courant", width: 140, render: (value) => value || "â€”" },
    { key: "status", label: "Statut", width: 120, render: (value) => value || "â€”" },
  ];

  const historyColumns = [
    { key: "priority", label: "Priorité", width: 110, pinned: true, render: (value) => <PriorityBadge value={value} /> },
    { key: "contract_no", label: "Contrat", width: 150, pinned: true, copyable: true },
    { key: "payment_details", label: "Paiements", width: 120, alwaysVisible: true, render: (value, row) => <PaymentDetailsButton contractNo={row.contract_no} className="planning-button secondary">Paiements</PaymentDetailsButton> },
    { key: "dpd", label: "DPD", width: 90, align: "right", render: (value) => value ?? "â€”" },
    { key: "glp", label: "GLP (DT)", width: 130, align: "right", render: (value) => `${money(value)} DT` },
    { key: "recommended_action", label: "Action recommandée", minWidth: 240, render: (value) => value || "â€”" },
  ];

  const loading = (dao && (detailQuery.loading && !detailQuery.data)) || (dao && (weeklyQuery.loading && !weeklyQuery.data));

  return (
    <div className="planning-stack">
      <TopProgress
        active={detailQuery.refreshing || weeklyQuery.refreshing || daoListQuery.refreshing}
        label="Rafraà®chissement de l'analyse DAO"
      />

      <PageHeader
        eyebrow="ANALYSE INDIVIDUELLE"
        title="Analyse DAO"
        description="Comparez les résultats de la semaine et l’historique du portefeuille pour un DAO."
        icon={UserRoundSearch}
        actions={<label className="planning-page-header-control">
          DAO
          <select value={dao} onChange={(event) => setDao(event.target.value)}>
            <option value="">Sélectionner</option>
            {daoList.map((entry) => <option key={entry.dao}>{entry.dao}</option>)}
          </select>
        </label>}
      />

      {daoListQuery.error && !daoListQuery.data && (
        <div className="planning-error" role="alert">
          <div>
            <strong>La liste des DAO est indisponible.</strong>
            <p style={{ margin: "4px 0 0" }}>{daoListQuery.error.message}</p>
          </div>
          <button className="planning-button secondary" onClick={daoListQuery.refresh}>Réessayer</button>
        </div>
      )}

      {dao && loading && (
        <div className="planning-stack" aria-busy="true">
          <SkeletonKpiGrid count={4} />
          <SkeletonTable rows={6} columns={8} />
        </div>
      )}

      {dao && (detailQuery.error || weeklyQuery.error) && (detail || weekly) && (
        <p className="planning-warning" role="alert">
          Le rafraà®chissement a échoué ({(detailQuery.error || weeklyQuery.error).message}). Les données affichées restent disponibles.
        </p>
      )}

      {dao && !detail && !detailQuery.loading && detailQuery.error && (
        <div className="planning-state-block is-error" role="alert">
          <h3>Historique du DAO indisponible</h3>
          <p>{detailQuery.error.message}</p>
          <div className="planning-state-actions">
            <button type="button" className="planning-button secondary" onClick={detailQuery.refresh}>Réessayer</button>
          </div>
        </div>
      )}

      {dao && weekly && (
        <section className="planning-panel">
          <SectionHeader
            eyebrow="SEMAINE SÉLECTIONNÉE"
            title="Résultats hebdomadaires"
            caption={weekly.week?.week_start || weekStart || "Semaine actuelle"}
            description={<>Base : MCR du {weekly.week?.baseline_snapshot_date}. Dernier MCR : {weekly.current_mcr?.snapshot_date || "indisponible"} · {weekly.summary?.treated || 0} traités / {weekly.summary?.planned || 0} planifiés prioritaires · taux {weekly.summary?.completion_rate == null ? "—" : `${weekly.summary.completion_rate.toFixed(1)} %`}</>}
          />
          <DataTable
            columns={weeklyColumns}
            rows={weekly.items || []}
            rowKey="id"
            loading={weeklyQuery.loading}
            refreshing={weeklyQuery.refreshing}
            error={null}
            ariaLabel="Résultats hebdomadaires du DAO"
            storageKey="dao-weekly"
            skeletonRows={6}
            emptyTitle="Planning hebdomadaire en attente"
            emptyMessage="Planning hebdomadaire en attente du MCR de base."
          />
        </section>
      )}

      {dao && !weekly && !weeklyQuery.loading && !weeklyQuery.error && (
        <div className="planning-state-block" role="status">
          <h3>Planning hebdomadaire en attente</h3>
          <p>Planning hebdomadaire en attente du MCR de base.</p>
        </div>
      )}

      {detail && (
        <section className="planning-panel">
          <SectionHeader eyebrow="HISTORIQUE" title="Portefeuille du snapshot" caption={detail.snapshot_date} />
          <div className="planning-kpi-grid">
            <KpiCard label="Crédits" value={formatNumber(detail.credits)} />
            <KpiCard label="GLP" value={`${money(detail.glp)} DT`} />
            <KpiCard label="PAR30" value={`${money(detail.par30)} DT`} />
            <KpiCard
              label="Taux de traitement"
              value={detail.treatment_rate == null ? "â€”" : `${detail.treatment_rate.toFixed(1)} %`}
              hint="Dossiers prioritaires avec au moins une action / dossiers prioritaires"
            />
          </div>
          <SectionHeader title="Dossiers prioritaires historiques" caption={`${detail.items?.length || 0} dossier(s)`} />
          <DataTable
            columns={historyColumns}
            rows={detail.items || []}
            rowKey="id"
            loading={false}
            error={null}
            ariaLabel="Dossiers prioritaires historiques"
            storageKey="dao-history"
            skeletonRows={6}
            emptyTitle="Aucun dossier prioritaire"
            emptyMessage="Aucun dossier prioritaire historique pour ce DAO sur ce snapshot."
          />
        </section>
      )}
    </div>
  );
}
