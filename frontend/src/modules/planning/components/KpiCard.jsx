export default function KpiCard({ label, value, detail, onClick }) {
  const content = <>
    <span className="planning-kpi-heading"><span>{label}</span>{onClick && <span className="planning-kpi-action" aria-hidden="true">↗</span>}</span>
    <strong>{value ?? "—"}</strong>{detail && <small>{detail}</small>}
  </>;

  return onClick
    ? <button type="button" className="planning-kpi is-clickable" onClick={onClick} aria-label={`${label} : ${value ?? "indisponible"}. Voir les détails`} title="Voir les détails">{content}</button>
    : <article className="planning-kpi">{content}</article>;
}
