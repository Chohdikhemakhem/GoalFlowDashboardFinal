import { useCallback, useState } from "react";
import { Play, ShieldCheck } from "lucide-react";
import { api } from "../../api";
import DataTable from "./components/ui/DataTable";
import PageHeader from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { SkeletonTable } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

export default function RuleTests({ api: apiProp }) {
  const [running, setRunning] = useState(false);

  const query = usePlanningQuery(
    useCallback((params, signal) => api.planningRuleTests({}, { signal }), []),
    {},
  );

  const data = query.data;

  async function run() {
    setRunning(true);
    try {
      await api.planningRuleTests({});
      query.refresh();
    } finally {
      setRunning(false);
    }
  }

  const columns = [
    { key: "name", label: "Scénario", minWidth: 260 },
    { key: "expected", label: "Attendu", minWidth: 200, render: (value) => String(value) },
    { key: "actual", label: "Obtenu", minWidth: 200, render: (value) => String(value) },
    {
      key: "ok",
      label: "Résultat",
      width: 100,
      render: (value) => <span className={`planning-priority ${value ? "planning-p5" : "planning-p1"}`}>{value ? "OK" : "KO"}</span>,
    },
  ];

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing || running} label={running ? "Exécution des scénarios" : "Rafraà®chissement du contrà´le"} />

      <PageHeader
        eyebrow="VALIDATION TECHNIQUE"
        title="Contrôle des règles"
        description="Scénarios exécutés dans le moteur métier, sans effet sur les données."
        icon={ShieldCheck}
        actions={<button
          type="button"
          className={`planning-button secondary${running ? " is-busy" : ""}`}
          onClick={run}
          disabled={running}
          aria-busy={running ? "true" : "false"}
        >
          {running ? (
            <>
              <span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" />
              <span className="planning-button-label">Exécutionâ€¦</span>
            </>
          ) : (
            <>
              <Play size={14} aria-hidden="true" />
              Relancer
            </>
          )}
        </button>}
      />

      {query.loading && !query.data && (
        <div className="planning-stack" aria-busy="true">
          <SkeletonTable rows={8} columns={4} />
        </div>
      )}

      {query.error && !query.data && (
        <div className="planning-state-block is-error" role="alert">
          <h3>Contrà´le des régles indisponible</h3>
          <p>{query.error.message}</p>
          <div className="planning-state-actions">
            <button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        </div>
      )}

      {data && (
        <>
          <div className={data.failed ? "planning-error" : "planning-success"} role="status">
            {data.passed} réussis à {data.failed} en échec
          </div>
          <DataTable
            columns={columns}
            rows={data.scenarios}
            rowKey="name"
            loading={false}
            error={null}
            ariaLabel="Scénarios de contrà´le des régles"
            storageKey="rule-tests"
            skeletonRows={8}
            emptyTitle="Aucun scénario"
            emptyMessage="Aucun scénario de contrà´le n'est défini."
          />
        </>
      )}
    </div>
  );
}
