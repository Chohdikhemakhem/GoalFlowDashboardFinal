import { useEffect, useRef, useState } from "react";
import { usePlanningQuery } from "./usePlanningQuery";

/**
 * Enveloppe d'écran : applique la stratégie de chargement commune
 * (annulation, anti-clignotement, conservation des données) et expose
 * le résultat ainsi qu'un indicateur de rafraîchissement.
 */
export default function usePlanningScreen(loader, params, { enabled = true } = {}) {
  const query = usePlanningQuery(loader, params, { enabled });
  return query;
}

export function usePreviousValue(value) {
  const ref = useRef(value);
  useEffect(() => {
    ref.current = value;
  }, [value]);
  return ref.current;
}

export function useAutoReset(condition, reset, delayMs = 4000) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (condition) {
      setArmed(true);
      const timer = window.setTimeout(() => {
        reset();
        setArmed(false);
      }, delayMs);
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [condition, delayMs, reset]);
  return armed;
}
