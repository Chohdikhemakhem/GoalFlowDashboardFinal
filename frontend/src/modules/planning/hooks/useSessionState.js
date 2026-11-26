import { useCallback, useEffect, useState } from "react";

/**
 * État mémorisé en sessionStorage (anonyme, aucune donnée sensible).
 * Repli silencieux si le stockage est indisponible.
 */
export function useSessionState(key, initialValue) {
  const [value, setValue] = useState(() => {
    try {
      const raw = window.sessionStorage.getItem(key);
      if (raw != null) return JSON.parse(raw);
    } catch { /* stockage indisponible */ }
    return typeof initialValue === "function" ? initialValue() : initialValue;
  });

  useEffect(() => {
    try {
      if (value === undefined) window.sessionStorage.removeItem(key);
      else window.sessionStorage.setItem(key, JSON.stringify(value));
    } catch { /* silencieux */ }
  }, [key, value]);

  const reset = useCallback(() => {
    try {
      window.sessionStorage.removeItem(key);
    } catch { /* silencieux */ }
    setValue(typeof initialValue === "function" ? initialValue() : initialValue);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  return [value, setValue, reset];
}
