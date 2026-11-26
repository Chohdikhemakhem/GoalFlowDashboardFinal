import { useCallback, useEffect, useMemo, useState } from "react";
import { CheckCircle2, HandCoins, ListChecks, Pencil, RotateCcw } from "lucide-react";
import { api } from "../../api";
import DataTable from "./components/ui/DataTable";
import { PaymentDetailsButton } from "../../components/PaymentDetailsModal";
import FilterBar from "./components/ui/FilterBar";
import KpiCard from "./components/ui/KpiCard";
import PageHeader from "./components/ui/PageHeader";
import TopProgress from "./components/ui/TopProgress";
import { SkeletonKpiGrid, SkeletonTable } from "./components/ui/Skeleton";
import usePlanningQuery, { useDebouncedValue } from "./hooks/usePlanningQuery";
import { actionLabel } from "./components/actionLabels";
import ActionForm from "./ActionForm";
import Drawer from "./components/ui/Drawer";

const FILTER_LABELS = {
  contract_no: () => "Contrat",
  dao: () => "DAO",
  agency: () => "Agence",
  action_type: () => "Type",
  from_date: () => "Du",
  to_date: () => "Au",
};

const ACTION_TYPES = [
  "CONTACTE",
  "NON_CONTACTE",
  "PROMESSE_DE_PAIEMENT",
  "PAIEMENT_EFFECTUE",
  "VISITE_EFFECTUEE",
  "DEPLACEMENT",
  "CLIENT_INJOIGNABLE",
  "DIFFICULTE_IDENTIFIEE",
  "ESCALADE",
];

export default function ActionsJournal({ api: apiProp, user, weekId, refreshKey, notify }) {
  const [filters, setFilters] = useState({ contract_no: "", action_type: "", dao: "", agency: "", from_date: "", to_date: "" });
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [editingAction, setEditingAction] = useState(null);

  const debounced = useDebouncedValue(filters, 300);

  const queryParams = useMemo(() => {
    const entries = Object.entries({
      ...debounced,
      week_id: weekId,
      limit: 50,
      offset: page * 50,
    }).filter(([, value]) => value !== "" && value != null);
    return Object.fromEntries(entries);
  }, [debounced, weekId, page]);

  const query = usePlanningQuery(
    useCallback((params, signal) => api.planningActions(params, { signal }), []),
    queryParams,
  );

  useEffect(() => { setPage(0); }, [weekId, refreshKey]);

  const data = query.data || { items: [], total: 0 };

  const columns = useMemo(() => [
    { key: "action_date", label: "Date action", width: 130 },
    {
      key: "created_at",
      label: "Enregistrée le / par",
      width: 190,
      render: (value, row) => `${value ? new Date(value).toLocaleString("fr-FR") : "—"} · ${row.created_by_user_name || "—"}`,
    },
    { key: "agent_name", label: "DAO", width: 180 },
    { key: "agency_name", label: "Agence", width: 200 },
    { key: "client_name", label: "Client / contrat", width: 220, render: (value, row) => row.contract_no ? `${value || "—"} · ${row.contract_no}` : value || "Prospection sans contrat" },
    { key: "payment_details", label: "Paiements", width: 120, alwaysVisible: true, render: (value, row) => row.contract_no ? <PaymentDetailsButton contractNo={row.contract_no} className="planning-button secondary">Paiements</PaymentDetailsButton> : "—" },
    { key: "action_type", label: "Type", width: 180, render: (value) => actionLabel(value) },
    { key: "result", label: "Résultat", minWidth: 180, render: (value) => value || "—" },
    { key: "comment", label: "Commentaire", minWidth: 220, render: (value) => value || "—" },
    {
      key: "promise",
      label: "Promesse",
      width: 190,
      render: (value, row) => row.promise_flag
        ? `${row.promise_amount ?? "—"} DT · ${row.promise_date ?? "—"}`
        : "—",
    },
    {
      key: "next_action",
      label: "Prochaine action",
      minWidth: 200,
      render: (value, row) => `${value || "—"}${row.next_action_date ? ` ${row.next_action_date}` : ""}`,
    },
  ], []);

  const activeFilters = Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value !== "" && value != null),
  );

  function update(key, value) {
    setFilters((current) => ({ ...current, [key]: value }));
    setPage(0);
  }

  function resetFilters() {
    setFilters({ contract_no: "", action_type: "", dao: "", agency: "", from_date: "", to_date: "" });
    setPage(0);
  }

  async function refresh() {
    setBusy(true);
    try {
      await query.refresh();
      notify("Journal actualisé.", "success");
    } catch (error) {
      notify("Échec de l'actualisation.", "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing} label="Rafraîchissement du journal" />

      <PageHeader
        eyebrow="SUIVI DES ACTIONS"
        title="Actions DAO"
        description="Journal chronologique des actions enregistrées dans votre périmètre."
        icon={ListChecks}
        actions={<button
          type="button"
          className={`planning-button secondary${busy ? " is-busy" : ""}`}
          onClick={refresh}
          disabled={busy}
          aria-busy={busy ? "true" : "false"}
        >
          {busy ? (
            <>
              <span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" />
              <span className="planning-button-label">Actualisation…</span>
            </>
          ) : (
            <>
              <RotateCcw size={14} aria-hidden="true" />
              Actualiser
            </>
          )}
        </button>}
      />

      <div className="planning-kpi-grid">
        <KpiCard label="Actions" value={data.summary?.actions ?? data.total} icon={ListChecks} tone="info" />
        <KpiCard label="Dossiers traités" value={data.summary?.treated_contracts ?? 0} icon={CheckCircle2} tone="success" />
        <KpiCard label="Promesses en cours" value={data.summary?.active_promises ?? 0} icon={HandCoins} tone="warning" />
      </div>

      <FilterBar filters={activeFilters} labels={FILTER_LABELS} onRemove={(key) => update(key, "")} onReset={resetFilters}>
        <label>
          Contrat
          <input value={filters.contract_no} onChange={(event) => update("contract_no", event.target.value)} placeholder="Recherche" />
        </label>
        <label>
          DAO
          <input value={filters.dao} onChange={(event) => update("dao", event.target.value)} placeholder="Recherche" />
        </label>
        <label>
          Agence
          <input value={filters.agency} onChange={(event) => update("agency", event.target.value)} placeholder="Recherche" />
        </label>
        <label>
          Type
          <select value={filters.action_type} onChange={(event) => update("action_type", event.target.value)}>
            <option value="">Tous</option>
            {ACTION_TYPES.map((value) => <option key={value}>{value}</option>)}
          </select>
        </label>
        <label>
          Du
          <input type="date" value={filters.from_date} onChange={(event) => update("from_date", event.target.value)} />
        </label>
        <label>
          Au
          <input type="date" value={filters.to_date} onChange={(event) => update("to_date", event.target.value)} />
        </label>
      </FilterBar>

      {query.loading && !query.data && <SkeletonTable rows={8} columns={10} />}

      <DataTable
        columns={columns}
        rows={data.items}
        rowKey="id"
        loading={query.loading}
        refreshing={query.refreshing}
        error={query.error}
        ariaLabel="Journal des actions DAO"
        storageKey="actions-journal"
        pagination={{
          page,
          pageSize: 50,
          total: data.total,
          onPage: setPage,
        }}
        skeletonRows={8}
        emptyTitle="Aucune action enregistrée"
        emptyMessage="Les actions saisies depuis le planning ou le calendrier apparaissent ici."
        renderRowActions={(row) => row.status !== "CANCELLED" && row.visit_reason !== "Prospection" ? (
          <button type="button" className="planning-button secondary" onClick={() => setEditingAction(row)}>
            <Pencil size={14} aria-hidden="true" />Modifier
          </button>
        ) : null}
      />

      <Drawer
        open={Boolean(editingAction)}
        onClose={() => setEditingAction(null)}
        title="Modifier une action"
        subtitle="L’ordre de mission associé sera synchronisé automatiquement."
        width={900}
      >
        {editingAction && (
          <ActionForm
            key={editingAction.id}
            api={apiProp}
            user={user}
            item={editingAction}
            editingAction={editingAction}
            notify={notify}
            onCancel={() => setEditingAction(null)}
            onSaved={async () => {
              setEditingAction(null);
              await query.refresh();
            }}
          />
        )}
      </Drawer>
    </div>
  );
}
