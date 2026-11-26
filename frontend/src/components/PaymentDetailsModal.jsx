import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "../api";

let documentScrollLock = null;

export function useDocumentScrollLock() {
  useEffect(() => {
    const body = document.body;
    const root = document.documentElement;
    if (documentScrollLock) {
      documentScrollLock.count += 1;
      return () => { documentScrollLock.count -= 1; };
    }

    const scrollY = window.scrollY;
    const scrollbarWidth = Math.max(0, window.innerWidth - root.clientWidth);
    documentScrollLock = {
      bodyStyles: Object.fromEntries(["left", "overflow", "paddingRight", "position", "right", "top", "width"].map((key) => [key, body.style[key]])),
      count: 1,
      rootOverflow: root.style.overflow,
      scrollY,
    };
    body.style.left = "0";
    body.style.overflow = "hidden";
    body.style.paddingRight = `${(Number.parseFloat(window.getComputedStyle(body).paddingRight) || 0) + scrollbarWidth}px`;
    body.style.position = "fixed";
    body.style.right = "0";
    body.style.top = `-${scrollY}px`;
    body.style.width = "100%";
    root.style.overflow = "hidden";

    return () => {
      const lock = documentScrollLock;
      if (!lock || --lock.count > 0) return;
      Object.assign(body.style, lock.bodyStyles);
      root.style.overflow = lock.rootOverflow;
      documentScrollLock = null;
      window.scrollTo(0, lock.scrollY);
    };
  }, []);
}

const dateLabel = (value) => value ? new Intl.DateTimeFormat("fr-FR", { dateStyle: "short" }).format(new Date(`${value}T00:00:00Z`)) : "—";

export function PaymentDetailsModal({ contractNo, onClose }) {
  const [payload, setPayload] = useState(null);
  const [error, setError] = useState("");
  useDocumentScrollLock();

  useEffect(() => {
    let active = true;
    setPayload(null);
    setError("");
    api.paymentDetails(contractNo).then((result) => {
      if (active) setPayload(result);
    }).catch((requestError) => {
      if (active) setError(requestError?.message || "Impossible de charger les paiements.");
    });
    return () => { active = false; };
  }, [contractNo]);

  return (
    <div className="modal-backdrop payment-details-backdrop" role="dialog" aria-modal="true" aria-label="Détails des paiements">
      <section className="modal-card modal-card-xl payment-details-modal">
        <div className="modal-title"><div><h3>Détails des paiements · {contractNo}</h3>{payload && <p className="muted">{payload.client_name || "Client non renseigné"} · {payload.agency_name || "Agence non renseignée"}</p>}</div><button className="icon-button" type="button" onClick={onClose}>Fermer</button></div>
        {!payload && !error && <p className="muted payment-details-modal__message">Chargement des échéances SCHEDULE…</p>}
        {error && <p className="notice notice-error payment-details-modal__message">{error}</p>}
        {payload && <>
          <div className="detail-grid payment-details-modal__summary"><div><strong>Échéances payées</strong><div>{payload.installments_paid} / {payload.installments_total}</div></div><div><strong>Restantes</strong><div>{payload.installments_remaining}</div></div><div><strong>Durée</strong><div>{payload.duration_days == null ? "Non disponible" : `${payload.duration_days} jours`}</div></div></div>
          <div className="table-scroll modal-table-scroll payment-details-modal__installments"><table><thead><tr><th>Échéance</th><th>Date d'échéance</th><th>Date de paiement</th><th>Jours de retard</th><th>Situation</th></tr></thead><tbody>{(payload.installments || []).map((row) => <tr key={row.installment_no}><td>{row.installment_no}</td><td>{dateLabel(row.due_date)}</td><td>{dateLabel(row.payment_date)}</td><td>{row.delay_days == null ? "—" : row.delay_days}</td><td>{row.status === "PAID" ? (row.delay_days > 0 ? "En retard" : row.delay_days < 0 ? "En avance" : "À temps") : row.status === "PARTIAL" ? "Partiellement payée" : "Non payée"}</td></tr>)}</tbody></table></div>
        </>}
      </section>
    </div>
  );
}

export function PaymentDetailsButton({ contractNo, className = "icon-button", children = "Paiements" }) {
  const [open, setOpen] = useState(false);
  if (!contractNo) return null;
  return <>
    <button type="button" className={className} onClick={(event) => { event.stopPropagation(); setOpen(true); }} aria-label={`Détails des paiements du contrat ${contractNo}`}>{children}</button>
    {open && createPortal(<PaymentDetailsModal contractNo={contractNo} onClose={() => setOpen(false)} />, document.body)}
  </>;
}
