import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

const ICONS = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
};

function ToastItem({ toast, onDismiss }) {
  const Icon = ICONS[toast.type] || Info;
  useEffect(() => {
    if (!toast.duration) return undefined;
    const timer = window.setTimeout(() => onDismiss(toast.id), toast.duration);
    return () => window.clearTimeout(timer);
  }, [toast.id, toast.duration, onDismiss]);
  return (
    <div className={`planning-toast is-${toast.type || "info"}`} role={toast.type === "error" ? "alert" : "status"}>
      <Icon size={16} aria-hidden="true" />
      <p>{toast.message}</p>
      <button
        type="button"
        className="planning-toast-close planning-button secondary"
        style={{ minHeight: 28, padding: "2px 8px" }}
        onClick={() => onDismiss(toast.id)}
        aria-label="Fermer la notification"
      >
        <X size={14} aria-hidden="true" />
      </button>
    </div>
  );
}

export function ToastHost({ toasts, onDismiss }) {
  if (!toasts.length) return null;
  return (
    <div className="planning-toast-host" aria-live="polite" aria-atomic="false">
      {toasts.map((toast) => <ToastItem key={toast.id} toast={toast} onDismiss={onDismiss} />)}
    </div>
  );
}

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const counter = useRef(0);
  const dismiss = useCallback((id) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);
  const push = useCallback((message, type = "info", duration = 4200) => {
    counter.current += 1;
    const id = `planning-toast-${counter.current}`;
    setToasts((current) => [...current.slice(-3), { id, message, type, duration }]);
    return id;
  }, []);
  return { toasts, push, dismiss };
}
