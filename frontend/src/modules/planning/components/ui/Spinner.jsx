export default function Spinner({ label = "Chargement en cours", size = 16 }) {
  return (
    <span
      className="planning-spinner"
      style={{ width: size, height: size }}
      role="progressbar"
      aria-label={label}
    />
  );
}

export function ButtonLoading({ label = "En cours…", busyLabel, ...rest }) {
  return (
    <button type="button" className="planning-button is-busy" disabled aria-busy="true" {...rest}>
      <Spinner label="" size={14} />
      <span className="planning-button-label">{busyLabel || label}</span>
    </button>
  );
}
