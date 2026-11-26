import { SearchX } from "lucide-react";

export default function EmptyState({
  title = "Aucune donnée",
  message,
  actionLabel,
  onAction,
  icon: Icon = SearchX,
  compact = false,
}) {
  return (
    <div className="planning-state-block" role="status">
      <span className="planning-state-icon" aria-hidden="true">
        <Icon size={compact ? 18 : 22} />
      </span>
      <h3>{title}</h3>
      {message && <p>{message}</p>}
      {actionLabel && onAction && (
        <div className="planning-state-actions">
          <button type="button" className="planning-button secondary" onClick={onAction}>
            {actionLabel}
          </button>
        </div>
      )}
    </div>
  );
}
