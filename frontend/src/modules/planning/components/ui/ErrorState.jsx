import { useState } from "react";
import { AlertTriangle, ChevronDown, RotateCcw } from "lucide-react";

export default function ErrorState({
  title = "Données indisponibles",
  error,
  onRetry,
  retryLabel = "Réessayer",
  keepDataHint = false,
}) {
  const [showDetail, setShowDetail] = useState(false);
  const detail = error instanceof Error ? error.message : String(error || "");
  return (
    <div className="planning-state-block is-error" role="alert">
      <span className="planning-state-icon" aria-hidden="true">
        <AlertTriangle size={22} />
      </span>
      <h3>{title}</h3>
      <p>
        {detail || "Une erreur inattendue est survenue."}
        {keepDataHint ? " Les données déjà affichées restent visibles." : ""}
      </p>
      <div className="planning-state-actions">
        {onRetry && (
          <button type="button" className="planning-button secondary" onClick={onRetry}>
            <RotateCcw size={14} aria-hidden="true" />
            {retryLabel}
          </button>
        )}
        <button
          type="button"
          className="planning-button secondary"
          onClick={() => setShowDetail((value) => !value)}
          aria-expanded={showDetail}
        >
          <ChevronDown size={14} aria-hidden="true" />
          {showDetail ? "Masquer le détail" : "Détail technique"}
        </button>
      </div>
      {showDetail && (
        <details className="planning-error-detail">
          <summary className="planning-muted">Trace brute (débogage)</summary>
          {detail}
        </details>
      )}
    </div>
  );
}
