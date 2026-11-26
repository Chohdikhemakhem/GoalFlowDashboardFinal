import { useEffect, useRef } from "react";
import { X } from "lucide-react";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export default function Drawer({ open, onClose, title, subtitle, children, footer, width = 900 }) {
  const dialogRef = useRef(null);
  const previousFocus = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    previousFocus.current = document.activeElement;
    const node = dialogRef.current;
    const focusables = node?.querySelectorAll(FOCUSABLE) || [];
    focusables[0]?.focus();
    function onKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        onClose();
        return;
      }
      if (event.key !== "Tab" || !node) return;
      const list = Array.from(node.querySelectorAll(FOCUSABLE)).filter((el) => el.offsetParent !== null);
      if (!list.length) return;
      const first = list[0];
      const last = list[list.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      previousFocus.current?.focus?.();
    };
  }, [open, onClose]);

  if (!open) return null;
  return (
    <div className="planning-modal-backdrop" role="presentation" onClick={onClose}>
      <section
        ref={dialogRef}
        className="planning-modal"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        style={{ width: `min(${width}px, 100%)` }}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="planning-drawer-header">
          <div className="planning-heading">
            <div>
              <h2>{title}</h2>
              {subtitle && <p>{subtitle}</p>}
            </div>
            <button type="button" className="planning-button secondary" onClick={onClose} aria-label="Fermer (Échap)">
              <X size={14} aria-hidden="true" />
              Fermer
            </button>
          </div>
        </div>
        <div className="planning-drawer-section">{children}</div>
        {footer && <div className="planning-drawer-footer">{footer}</div>}
      </section>
    </div>
  );
}
