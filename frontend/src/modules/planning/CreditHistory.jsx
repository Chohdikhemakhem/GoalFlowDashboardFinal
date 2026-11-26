import { useCallback, useMemo, useState } from "react";
import { History, Search } from "lucide-react";
import { api } from "../../api";
import PriorityBadge from "./components/PriorityBadge";
import DataTable from "./components/ui/DataTable";
import PageHeader, { SectionHeader } from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";
import { SkeletonTable } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

export default function CreditHistory({ api: apiProp, initialContract, money, notify }) {
  const [contract, setContract] = useState(initialContract || "");
  const [loadedContract, setLoadedContract] = useState(initialContract || "");

  const queryParams = useMemo(() => (loadedContract ? { contract: loadedContract } : {}), [loadedContract]);

  const query = usePlanningQuery(
    useCallback((params, signal) => api.planningHistory(params.contract, { signal }), []),
    queryParams,
    { enabled: Boolean(loadedContract) },
  );

  const data = query.data;

  const columns = useMemo(() => [
    { key: "snapshot_date", label: "Date", width: 130 },
    { key: "dpd", label: "DPD", width: 90, align: "right", render: (value) => value ?? "â€”" },
    { key: "glp", label: "GLP (DT)", width: 130, align: "right", render: (value) => `${money(value)} DT` },
    { key: "par_level", label: "PAR", width: 150, render: (value) => value || "â€”" },
    { key: "final_score", label: "Score", width: 90, align: "right", render: (value) => value ?? "â€”" },
    { key: "priority", label: "Priorité", width: 110, render: (value) => <PriorityBadge value={value} /> },
    { key: "recommended_action", label: "Action recommandée", minWidth: 240, render: (value) => value || "â€”" },
  ], [money]);

  function load(event) {
    event.preventDefault();
    const value = contract.trim();
    if (!value) return;
    setLoadedContract(value);
  }

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing} label="Rafraà®chissement de l'historique" />
      <PageHeader
        eyebrow="TRAÇABILITÉ"
        title="Historique dossier"
        description="Retrouvez les snapshots MCR, la priorité et toutes les actions conservées pour un contrat."
        icon={History}
        actions={loadedContract ? <PaymentDetailsButton contractNo={loadedContract} className="planning-button secondary">Détails des paiements</PaymentDetailsButton> : null}
      />
      <form className="planning-history-search" onSubmit={load}>
        <label>
          Numéro de contrat
          <input
            value={contract}
            onChange={(event) => setContract(event.target.value)}
            required
            aria-label="Numéro de contrat"
          />
        </label>
        <button type="submit" className="planning-button"><Search size={15} aria-hidden="true" />Afficher l’historique</button>
      </form>

      {query.loading && !query.data && (
        <div className="planning-stack" aria-busy="true">
          <SkeletonTable rows={6} columns={7} />
        </div>
      )}

      {!loadedContract && !query.loading && (
        <div className="planning-state-block" role="status">
          <h3>Historique dossier</h3>
          <p>Saisissez un numéro de contrat puis « Afficher » pour consulter les snapshots MCR et les actions enregistrées.</p>
        </div>
      )}

      {query.error && (
        <div className="planning-error" role="alert">
          <div>
            <strong>L'historique n'a pas pu àªtre chargé.</strong>
            <p style={{ margin: "4px 0 0" }}>{query.error.message}</p>
          </div>
          <button className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
        </div>
      )}

      {data && (
        <>
          {!data.items.length && (
            <p className="planning-warning">
              Les données MCR de ce snapshot ont été supprimées ; les actions conservées restent consultables.
            </p>
          )}
          <SectionHeader eyebrow="ÉVOLUTION DU DOSSIER" title="Snapshots MCR et priorité" caption={`${data.items.length} snapshot(s)`} />
          <DataTable
            columns={columns}
            rows={data.items}
            rowKey="id"
            loading={false}
            error={null}
            ariaLabel="Snapshots MCR du contrat"
            storageKey="credit-history"
            skeletonRows={6}
            emptyTitle="Aucun snapshot"
            emptyMessage="Aucun snapshot MCR n'est conservé pour ce contrat."
          />
          <SectionHeader eyebrow="JOURNAL" title="Actions enregistrées" caption={`${data.actions?.length || 0} action(s)`} />
          {data.actions?.length ? (
            <div className="planning-history-timeline">
              {data.actions.map((action) => (
                <article key={action.id}>
                  <span className="planning-history-marker" aria-hidden="true" />
                  <div>
                    <div className="planning-history-action-head"><strong>{action.action_type}</strong><time>{action.action_date}</time></div>
                    <p>{action.result || "Résultat non précisé"}</p>
                    {action.promise_flag && <span className="pl-badge pl-badge--warning">Promesse : {money(action.promise_amount)} DT le {action.promise_date}</span>}
                    {action.comment && <blockquote>{action.comment}</blockquote>}
                  </div>
                </article>
              ))}
            </div>
          ) : (
            <p className="planning-muted">Aucune action enregistrée.</p>
          )}
        </>
      )}
    </div>
  );
}
