import { useCallback, useEffect, useRef, useState } from "react";

export function useDebouncedValue(value, delayMs = 300) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}

const SHOW_DELAY_MS = 150;
const MIN_VISIBLE_MS = 300;
const REQUEST_TIMEOUT_MS = 30000;

function timeoutError() {
  const error = new Error("La requête a dépassé le délai de 30 secondes. Vérifiez la connexion réseau puis réessayez.");
  error.code = "timeout";
  return error;
}

/**
 * Machine d'états unique du module Planning :
 *   idle (désactivé) → loading (premier chargement) → success | error
 *   success → refreshing → success | error
 * - Une réponse vide ([] / 0 / objet sans ligne) est un succès : l'écran affiche son état vide, jamais le squelette.
 * - Tous les chemins convergent vers un état final : succès, erreur, annulation (remplacée par une requête plus récente), réponse obsolète, démontage, timeout.
 * - Les temporisateurs (apparition, durée minimale, timeout) sont toujours nettoyés au démontage ou au démarrage d'une nouvelle requête.
 * - Une annulation volontaire ne laisse jamais l'écran en chargement : si aucune requête ne la remplace, l'état revient à idle.
 *
 * @param loader  (params, signal) => Promise<data>
 * @param params  objet sérialisable — toute modification déclenche une nouvelle requête.
 * @param opts    { enabled } — false : état idle, données précédentes conservées, aucun chargement.
 */
export default function usePlanningQuery(loader, params, { enabled = true } = {}) {
  // Premier rendu : chargement immédiat pour une requête activée (sinon l'écran
  // lirait « données absentes » avant même le montage de l'effet). Une requête
  // désactivée démarre en état idle : jamais de squelette infini.
  const [state, setState] = useState(() => ({
    data: null,
    error: null,
    loading: enabled,
    refreshing: false,
    loadedOnce: false,
  }));
  const [runId, setRunId] = useState(0);
  const requestSeq = useRef(0);
  const mounted = useRef(true);
  const paramsKey = JSON.stringify(params ?? {});
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!enabled) {
      // Invalide les temporisateurs éventuellement en vol d'une requête abandonnée.
      requestSeq.current += 1;
      setState((current) => ({ ...current, loading: false, refreshing: false, error: null }));
      return undefined;
    }

    const seq = ++requestSeq.current;
    const controller = new AbortController();
    const startedAt = Date.now();
    let shown = false;
    let settled = false;
    let showTimer = 0;
    let hideTimer = 0;
    let timeoutTimer = 0;

    const isCurrent = () => mounted.current && seq === requestSeq.current;
    // Premier chargement : le squelette apparaît immédiatement (sinon on montrait un état vide trompeur).
    setState((current) => (current.loadedOnce ? current : { ...current, loading: true }));

    // Anti-clignotement : l'indicateur de rafraîchissement n'apparaît qu'après ~150 ms.
    showTimer = window.setTimeout(() => {
      shown = true;
      if (!isCurrent()) return;
      setState((current) => ({
        ...current,
        loading: !current.loadedOnce,
        refreshing: current.loadedOnce,
      }));
    }, SHOW_DELAY_MS);

    const settle = (next) => {
      if (settled) return;
      settled = true;
      window.clearTimeout(showTimer);
      window.clearTimeout(timeoutTimer);
      const elapsed = Date.now() - startedAt;
      const remaining = shown ? Math.max(0, MIN_VISIBLE_MS - elapsed) : 0;
      hideTimer = window.setTimeout(() => {
        if (!isCurrent()) return;
        setState(next);
      }, remaining);
    };

    // Filet de sécurité : aucun chargement ne reste indéfini.
    timeoutTimer = window.setTimeout(() => {
      settle(timeoutError());
      controller.abort();
    }, REQUEST_TIMEOUT_MS);

    loaderRef.current(params, controller.signal)
      .then((data) => {
        settle({ data, error: null, loading: false, refreshing: false, loadedOnce: true });
      })
      .catch((error) => {
        if (error?.name === "AbortError") return; // requête remplacée par une plus récente : c'est elle qui pilote l'état
        settle((current) => ({
          ...current,
          error,
          loading: false,
          refreshing: false,
          loadedOnce: true,
        }));
      });

    return () => {
      window.clearTimeout(showTimer);
      window.clearTimeout(hideTimer);
      window.clearTimeout(timeoutTimer);
      controller.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [paramsKey, runId, enabled]);

  const refresh = useCallback(() => setRunId((value) => value + 1), []);

  const setData = useCallback((updater) => {
    setState((current) => ({ ...current, data: typeof updater === "function" ? updater(current.data) : updater }));
  }, []);

  return { ...state, refresh, setData };
}
