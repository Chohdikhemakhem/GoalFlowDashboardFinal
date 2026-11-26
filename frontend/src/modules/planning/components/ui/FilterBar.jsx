import { RotateCcw, X } from "lucide-react";

export function filterChips(filters, labels) {
  return Object.entries(filters || {})
    .filter(([, value]) => value !== "" && value != null)
    .map(([key, value]) => {
      const label = labels[key];
      if (!label) return null;
      return { key, label: typeof label === "function" ? label(value) : label, value };
    })
    .filter(Boolean);
}

export default function FilterBar({
  children,
  filters,
  labels,
  onRemove,
  onReset,
  resetLabel = "Réinitialiser",
  collapsible = false,
}) {
  const chips = filterChips(filters, labels);
  const content = (
    <>
      <div className="planning-filterbar-fields">{children}</div>
      {(chips.length > 0 || onReset) && (
        <div className="planning-filterbar-footer">
          {chips.length > 0 && (
            <div className="planning-filter-chips" aria-label="Filtres actifs">
              {chips.map((chip) => (
                <span className="planning-filter-chip" key={chip.key}>
                  {chip.label} : {String(chip.value)}
                  {onRemove && (
                    <button
                      type="button"
                      onClick={() => onRemove(chip.key)}
                      aria-label={`Retirer le filtre ${chip.label}`}
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  )}
                </span>
              ))}
            </div>
          )}
          {onReset && (
            <button type="button" className="planning-button secondary" onClick={onReset}>
              <RotateCcw size={14} aria-hidden="true" />
              {resetLabel}
            </button>
          )}
        </div>
      )}
    </>
  );
  return (
    <div className={`planning-filterbar${collapsible ? " planning-filterbar--collapsible" : ""}`}>
      {collapsible ? (
        <details>
          <summary>Filtres avancés {chips.length > 0 ? `· ${chips.length} actif${chips.length > 1 ? "s" : ""}` : ""}</summary>
          {content}
        </details>
      ) : content}
    </div>
  );
}
