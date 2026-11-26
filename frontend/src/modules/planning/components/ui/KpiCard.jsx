import { TrendingDown, TrendingUp } from "lucide-react";

export function EvolutionValue({ evolution, formatValue, direction = "neutral" }) {
  if (!evolution) return null;
  const { reference, current, delta, delta_pct: deltaPct } = evolution;
  const change = Number(delta);
  const tone = !Number.isFinite(change) || change === 0 || direction === "neutral"
    ? "neutral"
    : ((direction === "lower" && change < 0) || (direction === "higher" && change > 0))
      ? "good"
      : "bad";
  const signedDelta = delta == null
    ? "—"
    : `${change > 0 ? "+" : change < 0 ? "−" : ""}${formatValue(Math.abs(change))}`;
  const signedPercent = deltaPct == null
    ? (reference === 0 ? "— (référence nulle)" : "—")
    : `${Number(deltaPct) > 0 ? "+" : ""}${Number(deltaPct).toFixed(1)} %`;
  return (
    <span className={`planning-evolution-value is-${tone}`}>
      <span>Référence {reference == null ? "—" : formatValue(reference)}</span>
      <span aria-hidden="true">→</span>
      <span>Actuel {current == null ? "—" : formatValue(current)}</span>
      <small>Évolution : {signedDelta} ({signedPercent})</small>
    </span>
  );
}

export default function KpiCard({
  label,
  value,
  detail,
  trend,
  tone = "neutral",
  onClick,
  hint,
  icon: Icon,
  valueTitle,
  detailTitle,
  destinationLabel,
  evolution,
  formatEvolutionValue,
  evolutionDirection,
}) {
  const TrendIcon = trend?.direction === "up" ? TrendingUp : trend?.direction === "down" ? TrendingDown : null;
  const content = (
    <>
      <span className="planning-kpi-heading">
        {Icon && (
          <span className={`planning-kpi-icon is-${tone}`} aria-hidden="true">
            <Icon size={17} strokeWidth={1.8} />
          </span>
        )}
        <span className="planning-kpi-label">{label}</span>
        {trend?.text && (
          <span
            className={`planning-kpi-trend is-${trend.tone || tone}`}
            title={trend.label || trend.text}
          >
            {TrendIcon && <TrendIcon size={13} aria-hidden="true" />}
            {trend.text}
          </span>
        )}
      </span>
      <strong
        className="planning-kpi-value"
        title={valueTitle || (value == null || value === "—" ? "Donnée non disponible" : undefined)}
      >
        {value ?? "—"}
      </strong>
      {(detail || hint) && (
        <small title={detailTitle || (detail === "—" ? "Donnée non disponible" : undefined)}>
          {detail || hint}
        </small>
      )}
      {evolution && formatEvolutionValue && (
        <EvolutionValue
          evolution={evolution}
          formatValue={formatEvolutionValue}
          direction={evolutionDirection}
        />
      )}
      {onClick && destinationLabel && (
        <span className="planning-kpi-destination">{destinationLabel} <span aria-hidden="true">→</span></span>
      )}
    </>
  );

  const className = `planning-kpi${onClick ? " is-clickable" : ""}${Icon ? " has-icon" : ""}${evolution ? " has-evolution" : ""}${tone !== "neutral" ? ` is-${tone}` : ""}`;
  const ariaLabel = onClick
    ? `${label} : ${value ?? "donnée non disponible"}. ${destinationLabel || "Voir les détails"}`
    : undefined;

  if (onClick) {
    return (
      <button type="button" className={className} onClick={onClick} aria-label={ariaLabel}>
        {content}
      </button>
    );
  }

  return <article className={className}>{content}</article>;
}

export function StatusBadge({ value }) {
  const map = {
    TODO: { label: "À faire", cls: "p4" },
    IN_PROGRESS: { label: "En cours", cls: "p3" },
    DONE: { label: "Traité", cls: "p5" },
    REGULARIZED: { label: "Régularisé", cls: "p5" },
    FAIT: { label: "Fait", cls: "p5" },
    NON_REALISE: { label: "Non réalisé", cls: "p2" },
    A_FAIRE: { label: "À faire", cls: "p4" },
  };
  const entry = map[value] || { label: String(value ?? "—"), cls: "p4" };
  return <span className={`planning-priority planning-${entry.cls}`}>{entry.label}</span>;
}
