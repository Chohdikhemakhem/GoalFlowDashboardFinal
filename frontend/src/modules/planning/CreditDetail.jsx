import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, X } from "lucide-react";
import { api } from "../../api";
import ReasonsList from "./components/ReasonsList";
import ScoreBreakdown from "./components/ScoreBreakdown";
import PriorityBadge from "./components/PriorityBadge";
import ParBadge from "./components/ParBadge";
import { EvolutionValue } from "./components/ui/KpiCard";
import Drawer from "./components/ui/Drawer";
import TopProgress from "./components/ui/TopProgress";
import { actionLabel } from "./components/actionLabels";
import ActionForm from "./ActionForm";

function Fact({ label, value, hint }) {
  return (
    <span title={hint}>
      <span style={{ display: "block", fontSize: 12, color: "var(--planning-text-muted)" }}>{label}</span>
      <strong style={{ fontSize: 14 }}>{value ?? "—"}</strong>
    </span>
  );
}

function Collapsible({ title, defaultOpen = true, children }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="planning-drawer-section-item">
      <button
        type="button"
        className="planning-collapse-heading"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <h3 style={{ margin: 0 }}>{title}</h3>
        <ChevronRight size={16} aria-hidden="true" style={{ transform: open ? "rotate(90deg)" : "none", transition: "transform .15s ease" }} />
      </button>
      {open && <div style={{ display: "grid", gap: 12 }}>{children}</div>}
    </section>
  );
}

export default function CreditDetail({ row, user, api: apiProp, onClose, onAction, money, notify, prevRow, nextRow, onNavigate }) {
  const [detail, setDetail] = useState(null);
  const [error, setError] = useState("");
  const [loadedFor, setLoadedFor] = useState("");

  useEffect(() => {
    let alive = true;
    const controller = new AbortController();
    setDetail(null);
    setError("");
    setLoadedFor(row.contract_no);
    api.planningItem(row.contract_no, { snapshot_date: row.snapshot_date }, { signal: controller.signal })
      .then((data) => { if (alive) setDetail(data); })
      .catch((err) => {
        if (err?.name === "AbortError") return;
        if (alive) setError(err.message);
      });
    return () => {
      alive = false;
      controller.abort();
    };
  }, [row, api]);

  const title = `${row.client_name || row.client_id || "Dossier"} · ${row.contract_no}`;
  const subtitle = `${row.agent_name || "—"} · ${row.agency_name || "—"} · ${row.snapshot_date}`;

  return (
    <Drawer
      open
      onClose={onClose}
      title={title}
      subtitle={subtitle}
      footer={(
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12, flexWrap: "wrap" }}>
          <button
            type="button"
            className="planning-button secondary"
            disabled={!prevRow}
            onClick={() => onNavigate?.(-1)}
            aria-label="Dossier précédent"
          >
            <ChevronLeft size={14} aria-hidden="true" />
            Précédent
          </button>
          <span className="planning-muted">{prevRow ? "←" : ""} {nextRow ? "→" : ""} Navigation dans la liste</span>
          <button
            type="button"
            className="planning-button secondary"
            disabled={!nextRow}
            onClick={() => onNavigate?.(1)}
            aria-label="Dossier suivant"
          >
            Suivant
            <ChevronRight size={14} aria-hidden="true" />
          </button>
        </div>
      )}
    >
      <TopProgress active={!detail && !error} label="Chargement du dossier" />
      {error && (
        <div className="planning-error" role="alert">
          <div>
            <strong>Le dossier n'a pas pu être chargé.</strong>
            <p style={{ margin: "4px 0 0" }}>{error}</p>
          </div>
        </div>
      )}
      {!detail && !error && (
        <div className="planning-skeleton planning-skeleton-panel" aria-hidden="true" />
      )}
      {detail && (
        <>
          <div className="planning-facts">
            <Fact label="Priorité" value={<PriorityBadge value={detail.priority} />} />
            <Fact label="DPD" value={`${detail.dpd ?? "—"} j`} hint="Jours de retard" />
            <Fact label="PAR" value={detail.par_level ? <ParBadge value={detail.par_level} /> : "—"} hint="Tranche de retard" />
            <Fact label="GLP" value={`${money(detail.glp)} DT`} hint="Encours total" />
            <Fact label="Total dû" value={`${money(detail.total_due)} DT`} />
            <Fact label="Échéance totale" value={`${money(detail.total_scheduled)} DT`} />
          </div>

          <section className="planning-panel planning-item-comparison" aria-label="Comparaison avec le dernier MCR">
            <h3>Référence du dossier → dernier MCR</h3>
            {detail.latest_mcr ? (
              <>
                <p className="planning-muted">Dernier MCR importé : {detail.latest_mcr.snapshot_date}</p>
                <EvolutionValue
                  evolution={detail.comparison?.glp}
                  formatValue={(value) => `${money(value)} DT`}
                />
                <div className="planning-latest-risk">
                  <span>DPD : {detail.dpd ?? "—"} → {detail.latest_mcr.dpd ?? "—"} jours</span>
                  <span>PAR : {detail.par_level || "—"} → {detail.latest_mcr.par_level || "—"}</span>
                  <span>Priorité : {detail.priority || "—"} → {detail.latest_mcr.priority || "—"}</span>
                  <span>Score : {detail.final_score ?? "—"} → {detail.latest_mcr.score ?? "—"}</span>
                </div>
              </>
            ) : <p className="planning-muted">Dossier absent ou indisponible dans le dernier MCR.</p>}
          </section>

          <Collapsible title="Pourquoi ce dossier est prioritaire ?">
            <ReasonsList reasons={detail.risk_reasons} />
          </Collapsible>

          <Collapsible title="Décomposition du score">
            <ScoreBreakdown breakdown={detail.score_breakdown} riskScore={detail.risk_score} finalScore={detail.final_score} />
          </Collapsible>

          <Collapsible title="Évolution J / J-1">
            {detail.previous ? (
              <p className="planning-muted">
                {detail.previous.snapshot_date} : DPD {detail.previous.dpd} · GLP {money(detail.previous.glp)} DT.
                Aujourd'hui : DPD {detail.dpd} · GLP {money(detail.glp)} DT.
              </p>
            ) : (
              <p className="planning-muted">Premier snapshot disponible : aucune évolution n'est calculée.</p>
            )}
          </Collapsible>

          <Collapsible title="Identité et échéances" defaultOpen={false}>
            <div className="planning-facts">
              <Fact label="Client" value={detail.client_id || "—"} />
              <Fact label="Catégorie" value={detail.source_data?.category_desc || "—"} />
              <Fact label="Décaissement" value={detail.source_data?.disbursement_date || "—"} />
              <Fact label="Échéance" value={detail.source_data?.maturity_date || "—"} />
              <Fact label="Prochaine échéance" value={detail.source_data?.next_schedule_date || "—"} />
            </div>
          </Collapsible>

          <Collapsible title="Actions DAO" defaultOpen={false}>
            {detail.actions?.length ? (
              <ul className="planning-reasons">
                {detail.actions.map((action) => (
                  <li key={action.id}>
                    {action.action_date} · {actionLabel(action.action_type)} · {action.result || "—"}
                    {action.promise_flag && ` · promesse ${money(action.promise_amount)} DT le ${action.promise_date}`}
                    {action.comment && ` · ${action.comment}`}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="planning-muted">Aucune action enregistrée.</p>
            )}
          </Collapsible>

          <ActionForm api={api} user={user} item={detail} expectedVisit={row} onSaved={onAction} notify={notify} />
        </>
      )}
    </Drawer>
  );
}
