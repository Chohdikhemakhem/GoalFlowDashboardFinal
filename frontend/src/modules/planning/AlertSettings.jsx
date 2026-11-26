import { useCallback, useEffect, useState } from "react";
import { Save } from "lucide-react";
import { api as defaultApi } from "../../api";
import TopProgress from "./components/ui/TopProgress";
import { SkeletonPanel } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

function list(config, key, fallback) {
  return (config[key] || fallback).join(", ");
}

export default function AlertSettings({ api: apiProp, notify }) {
  const client = apiProp || defaultApi;
  const [config, setConfig] = useState(null);
  const [message, setMessage] = useState("");
  const [saving, setSaving] = useState(false);

  const query = usePlanningQuery(
    useCallback((params, signal) => client.planningAlertConfig({}, { signal }), [client]),
    {},
  );

  useEffect(() => {
    if (query.data?.config) setConfig(query.data.config);
  }, [query.data]);

  async function save() {
    setSaving(true);
    setMessage("");
    try {
      const result = await client.updatePlanningAlertConfig({ config });
      setConfig(result.config);
      setMessage("Configuration des alertes enregistrée.");
      notify("Configuration des alertes enregistrée.", "success");
    } catch (error) {
      setMessage(error.message);
      notify("Échec de l'enregistrement de la configuration.", "error");
    } finally {
      setSaving(false);
    }
  }

  function update(patch) {
    setConfig((current) => ({ ...current, ...patch }));
  }

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing || saving} label={saving ? "Enregistrement des paramètres" : "Rafraîchissement des paramètres"} />

      {query.loading && !query.data && (
        <div className="planning-stack" aria-busy="true">
          <SkeletonPanel height={220} />
        </div>
      )}

      {query.error && !query.data && (
        <div className="planning-state-block is-error" role="alert">
          <h3>Paramètres des alertes indisponibles</h3>
          <p>{query.error.message}</p>
          <div className="planning-state-actions">
            <button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        </div>
      )}

      {config && (
        <article className="planning-panel">
          <h3>Paramètres des alertes</h3>
          <p>Évaluation par défaut à 17:00, fuseau Africa/Tunis. Traité = action admissible ou dossier régularisé.</p>
          <div className="planning-inline-form">
            <label>Seuil J-3 (%)<input type="number" min="1" max="100" value={config.j3_threshold ?? 70} onChange={(event) => update({ j3_threshold: Number(event.target.value) })} /></label>
            <label>J-3 en jours ouvrés<input type="number" min="1" max="10" value={config.j3_workdays ?? 3} onChange={(event) => update({ j3_workdays: Number(event.target.value) })} /></label>
            <label>Seuil J-1 (%)<input type="number" min="1" max="100" value={config.j1_threshold ?? 90} onChange={(event) => update({ j1_threshold: Number(event.target.value) })} /></label>
            <label>J-1 en jours ouvrés<input type="number" min="1" max="10" value={config.j1_workdays ?? 1} onChange={(event) => update({ j1_workdays: Number(event.target.value) })} /></label>
            <label>Priorités au dénominateur<input value={list(config, "eligible_priorities", ["P1", "P2", "P3", "P4"])} onChange={(event) => update({ eligible_priorities: event.target.value.split(",").map((x) => x.trim().toUpperCase()).filter(Boolean) })} /></label>
            <label>Types d'action traités (vide = tous sauf NON_CONTACTE)<input value={(config.counted_action_types || []).join(", ")} onChange={(event) => update({ counted_action_types: event.target.value.trim() ? event.target.value.split(",").map((x) => x.trim().toUpperCase()).filter(Boolean) : null })} /></label>
            <label>Heure d'évaluation (Africa/Tunis)<input type="time" value={config.evaluation_time || "17:00"} onChange={(event) => update({ evaluation_time: event.target.value })} /></label>
            <label>Décalage de la base (jours avant lundi)<input type="number" min="1" max="14" value={config.baseline_offset_days ?? 2} onChange={(event) => update({ baseline_offset_days: Number(event.target.value) })} /></label>
            <label>Si le MCR attendu manque<select value={config.baseline_missing_policy || "WAIT"} onChange={(event) => update({ baseline_missing_policy: event.target.value })}><option value="WAIT">Attendre le samedi exact</option><option value="USE_LATEST_BEFORE">Utiliser la dernière date antérieure</option></select></label>
            <label>Heure de génération du lundi (Africa/Tunis)<input type="time" value={config.creation_time || "07:00"} onChange={(event) => update({ creation_time: event.target.value })} /></label>
            <label>Capacité journalière (avertissement)<input type="number" min="1" value={config.daily_capacity ?? 15} onChange={(event) => update({ daily_capacity: Number(event.target.value) })} /></label>
            <label>Destinataire e-mail override<input type="email" value={config.alert_email_override || ""} onChange={(event) => update({ alert_email_override: event.target.value || null })} /></label>
            <label>Jours ouvrés (0=lundi … 6=dimanche)<input value={list(config, "working_weekdays", [0, 1, 2, 3, 4])} onChange={(event) => update({ working_weekdays: event.target.value.split(",").map((x) => Number(x.trim())).filter((x) => Number.isInteger(x) && x >= 0 && x <= 6) })} /></label>
            <label>Jours fériés (YYYY-MM-DD)<input value={list(config, "holidays", [])} onChange={(event) => update({ holidays: event.target.value.split(",").map((x) => x.trim()).filter(Boolean) })} /></label>
          </div>
          <button type="button" className={`planning-button${saving ? " is-busy" : ""}`} onClick={save} disabled={saving} aria-busy={saving ? "true" : "false"} style={{ marginTop: 12 }}>
            {saving ? <><span className="planning-spinner" style={{ width: 14, height: 14 }} aria-hidden="true" /><span className="planning-button-label">Enregistrement…</span></> : <><Save size={14} aria-hidden="true" />Enregistrer les alertes</>}
          </button>
          {message && <p role="status" style={{ marginTop: 8 }}>{message}</p>}
        </article>
      )}
    </div>
  );
}
