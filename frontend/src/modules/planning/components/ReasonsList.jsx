export default function ReasonsList({ reasons = [] }) {
  if (!reasons.length) return <p className="planning-muted">Aucune raison détaillée disponible.</p>;
  return <ul className="planning-reasons">{reasons.map((reason, index) => <li key={`${reason.code}-${index}`}><span>{reason.label}</span>{reason.value != null && <strong>{String(reason.value)}</strong>}</li>)}</ul>;
}
