import { useEffect, useState } from "react";
import { api } from "../api";
import { PaymentDetailsButton, useDocumentScrollLock } from "./PaymentDetailsModal";

const dateLabel = (value) => value ? new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium" }).format(new Date(`${value}T00:00:00Z`)) : "Non disponible";
const money = (value) => value == null ? "Non disponible" : new Intl.NumberFormat("fr-FR", { style: "currency", currency: "TND", maximumFractionDigits: 3 }).format(Number(value));

export default function CreditDetailsModal({ contractNo, onClose }) {
  const [credit, setCredit] = useState(null);
  const [error, setError] = useState("");
  useDocumentScrollLock();
  useEffect(() => {
    let active = true;
    setCredit(null);
    setError("");
    api.creditDetails(contractNo).then((data) => { if (active) setCredit(data); }).catch((requestError) => { if (active) setError(requestError?.message || "Impossible de charger le crédit."); });
    return () => { active = false; };
  }, [contractNo]);

  return <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Détails du crédit">
    <section className="modal-card modal-card-xl credit-details-modal">
      <div className="modal-title"><div><h3>Détails du crédit · {contractNo}</h3><p className="muted">Informations disponibles dans le dernier MCR autorisé.</p></div><button className="icon-button" type="button" onClick={onClose}>Fermer</button></div>
      {!credit && !error && <p className="muted">Chargement du crédit…</p>}
      {error && <p className="notice notice-error">{error}</p>}
      {credit && <div className="credit-details-modal__body"><dl className="credit-details-grid">
        <div><dt>Contrat</dt><dd>{credit.contract_no}</dd></div><div><dt>Client</dt><dd>{credit.client_name || "Non disponible"}</dd></div><div><dt>N° client</dt><dd>{credit.client_id || "Non disponible"}</dd></div><div><dt>NCNI</dt><dd>{credit.client_ncni || "Non disponible"}</dd></div>
        <div><dt>Agence</dt><dd>{credit.agency_name || "Non disponible"}</dd></div><div><dt>GP responsable</dt><dd>{credit.agent_name || "Non disponible"}</dd></div><div><dt>Date de décaissement</dt><dd>{dateLabel(credit.disbursement_date)}</dd></div><div><dt>Montant décaissé</dt><dd>{money(credit.disbursement_amount)}</dd></div>
        <div><dt>Échéance finale</dt><dd>{dateLabel(credit.maturity_date)}</dd></div><div><dt>Taux d'intérêt</dt><dd>{credit.teg_rate == null ? "Non disponible" : `${credit.teg_rate} %`}</dd></div><div><dt>Encours GLP</dt><dd>{money(credit.glp)}</dd></div><div><dt>Situation</dt><dd>{credit.status || "Non disponible"}</dd></div>
        <div><dt>Retard</dt><dd>{credit.days_overdue == null ? "Non disponible" : `${credit.days_overdue} jours`}</dd></div><div><dt>Risque</dt><dd>{credit.risk_band || "Non disponible"}</dd></div><div><dt>Catégorie</dt><dd>{credit.category_desc || "Non disponible"}</dd></div><div><dt>Snapshot</dt><dd>{dateLabel(credit.snapshot_date)}</dd></div>
      </dl><div className="credit-details-actions"><PaymentDetailsButton contractNo={credit.contract_no}>Détails des paiements</PaymentDetailsButton></div></div>}
    </section>
  </div>;
}
