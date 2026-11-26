import { useCallback, useEffect, useMemo, useState } from "react";
import { CalendarPlus, CheckCircle2, LockKeyhole, RefreshCw, Save, Search, ShieldCheck, Undo2 } from "lucide-react";
import { api as defaultApi } from "../../api";
import TopProgress from "./components/ui/TopProgress";
import PageHeader from "./components/ui/PageHeader";
import { SkeletonPanel } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

const SECTION_DEFINITIONS = [
  {
    key: "business-rules",
    title: "Seuils actifs du moteur de priorité",
    description: "Seuils réellement lus par le moteur pour le taux de remboursement, le risque PAR30, le Schedule, TOTAL_DUE_AMT et la sortie opérationnelle.",
    fields: [
      ["business_rules.repayment_rate_max_p1", "Taux maximum déclenchant P1", "business_rules", "repayment_rate_max_p1", "number", 0, 100, "%"],
      ["business_rules.repayment_rate_max_p2", "Taux maximum déclenchant P2", "business_rules", "repayment_rate_max_p2", "number", 0, 100, "%"],
      ["business_rules.par30_risk_p1_days", "Passage PAR30 proche — P1", "business_rules", "par30_risk_p1_days", "number", 0, 30, "jours restants"],
      ["business_rules.par30_risk_p2_days", "Passage PAR30 proche — P2", "business_rules", "par30_risk_p2_days", "number", 0, 30, "jours restants"],
      ["business_rules.schedule_remaining_max_p1", "Reste Schedule maximum déclenchant P1", "business_rules", "schedule_remaining_max_p1", "number", 0, 100000000, "DT"],
      ["business_rules.schedule_remaining_max_p2", "Reste Schedule maximum déclenchant P2", "business_rules", "schedule_remaining_max_p2", "number", 0, 100000000, "DT"],
      ["business_rules.total_due_low_threshold", "Seuil maximum TOTAL_DUE_AMT déclenchant P2", "business_rules", "total_due_low_threshold", "number", 0, 100000000, "DT"],
      ["business_rules.j_minus_days", "Anticipation J−n", "business_rules", "j_minus_days", "number", 1, 31, "jours"],
      ["business_rules.planning_exit_dpd", "Sortie du Planning", "business_rules", "planning_exit_dpd", "number", 120, 10000, "jours DPD"],
    ],
  },
  {
    key: "par",
    title: "Classification descriptive PAR",
    description: "Bornes utilisées pour classer et filtrer les dossiers. Elles décrivent le portefeuille sans créer seules une priorité P1, P2 ou P3.",
    fields: [],
  },
  {
    key: "comparison",
    title: "Comparaison des snapshots",
    description: "Seuil d’alerte utilisé pour signaler un écart entre snapshots.",
    fields: [["comparison_gap_warning_days", "Écart déclenchant un avertissement", "", "comparison_gap_warning_days", "number", 0, 365, "jours"]],
  },
];

const PROTECTED_SECTIONS = [
  ["Compatibilité des anciennes versions", "Les anciens poids, normalisations, seuils de score, bornes DPD P1/P2 et libellés d’action restent conservés dans les configurations historiques, mais ne sont ni affichés ni appliqués comme règles opérationnelles."],
  ["Planification des visites", "Les délais post-décaissement, visites de contrôle, échéances hebdomadaires et statuts OVERDUE sont actuellement définis dans le service de visites et le générateur hebdomadaire. Ils restent protégés tant qu’une migration métier dédiée n’est pas validée."],
  ["Types d’actions et motifs", "Les codes VISITE_EFFECTUEE, DEPLACEMENT, recouvrement et les motifs de mission sont utilisés par les historiques et les documents. Leurs libellés ne sont pas modifiables depuis cette configuration générique."],
  ["Ordres de mission", "Les champs obligatoires, le téléphone à huit chiffres, les coordonnées géographiques, les contrôles de complétion et le format Word restent protégés par les schémas et services existants."],
  ["Sécurité et intégrité", "Les rôles, permissions, clés techniques, contraintes de base et calculs réglementaires ne sont jamais exposés comme paramètres modifiables."],
];

function clone(value) {
  return value == null ? value : JSON.parse(JSON.stringify(value));
}

function getPath(config, section, key) {
  return section ? config?.[section]?.[key] : config?.[key];
}

function setPath(config, section, key, value) {
  const next = clone(config) || {};
  if (section) next[section] = { ...(next[section] || {}), [key]: value };
  else next[key] = value;
  return next;
}

function displayValue(value) {
  if (value == null || value === "") return "Non renseigné";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function dateTime(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function valueChanged(left, right) {
  return JSON.stringify(left) !== JSON.stringify(right);
}

export default function RulesPage({ api: apiProp, user, onGenerated, notify }) {
  const client = apiProp || defaultApi;
  const isSuperAdmin = user?.role === "super_admin";
  const [formConfig, setFormConfig] = useState(null);
  const [comment, setComment] = useState("");
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [regenerating, setRegenerating] = useState(false);
  const [creatingWeek, setCreatingWeek] = useState(false);

  const query = usePlanningQuery(
    useCallback((params, signal) => client.planningRules({ signal }), [client]),
    {},
    { enabled: isSuperAdmin },
  );
  const data = query.data;
  const activeConfig = data?.active?.config || null;

  useEffect(() => {
    if (activeConfig) setFormConfig(clone(activeConfig));
  }, [activeConfig]);

  const filteredSections = useMemo(() => {
    const term = search.trim().toLocaleLowerCase("fr");
    if (!term) return SECTION_DEFINITIONS;
    return SECTION_DEFINITIONS.filter((section) => (
      `${section.title} ${section.description} ${section.fields.map((field) => field[1]).join(" ")}`
    ).toLocaleLowerCase("fr").includes(term)
    );
  }, [search]);

  const changed = Boolean(formConfig && activeConfig && valueChanged(formConfig, activeConfig));
  function updateField(section, key, type, rawValue) {
    const value = type === "number" ? (rawValue === "" ? "" : Number(rawValue)) : rawValue;
    setFormConfig((current) => setPath(current, section, key, value));
  }

  function updateBand(index, rawValue) {
    const value = rawValue === "" ? null : Number(rawValue);
    setFormConfig((current) => {
      const next = clone(current);
      next.par_bands = (next.par_bands || []).map((band, bandIndex) => bandIndex === index ? { ...band, max: value } : band);
      return next;
    });
  }

  function resetForm() {
    setFormConfig(clone(activeConfig));
    setComment("");
    setMessage("");
  }

  function validateLocally() {
    if (!formConfig) return "Configuration indisponible.";
    for (const section of SECTION_DEFINITIONS) {
      for (const [, label, group, key, type, min, max] of section.fields) {
        if (type !== "number") continue;
        const value = getPath(formConfig, group, key);
        if (value === "" || value == null || !Number.isFinite(Number(value)) || Number(value) < min || Number(value) > max) {
          return `${label} doit être compris entre ${min} et ${max}.`;
        }
      }
    }
    const rules = formConfig.business_rules || {};
    if (Number(rules.repayment_rate_max_p1) >= Number(rules.repayment_rate_max_p2)) {
      return "Le taux maximum P1 doit être strictement inférieur au taux maximum P2.";
    }
    if (Number(rules.schedule_remaining_max_p1) >= Number(rules.schedule_remaining_max_p2)) {
      return "Le reste Schedule maximum P1 doit être strictement inférieur au maximum P2.";
    }
    return null;
  }

  async function save() {
    const validationError = validateLocally();
    if (validationError) {
      setMessage(validationError);
      notify(validationError, "error");
      return;
    }
    if (!changed) {
      setMessage("Aucune modification à enregistrer.");
      return;
    }
    const confirmed = window.confirm("Cette modification créera une nouvelle version et sera enregistrée dans l’audit. Les missions historiques ne seront pas recalculées automatiquement. Continuer ?");
    if (!confirmed) return;
    setBusy(true);
    setMessage("");
    try {
      const result = await client.updatePlanningRules({ config: formConfig, comment: comment.trim() || null });
      setMessage(`Version ${result.version} enregistrée.`);
      notify(`Version ${result.version} enregistrée.`, "success");
      query.refresh();
    } catch (error) {
      setMessage(error.message);
      notify("Échec de l’enregistrement de la version.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function regenerate() {
    if (!window.confirm("Régénérer le planning avec la version active ? Les actions existantes seront conservées.")) return;
    setRegenerating(true);
    try {
      await client.generatePlanning();
      notify("Planning régénéré avec la configuration active.", "success");
      onGenerated?.();
      setMessage("Planning régénéré avec la configuration active.");
    } catch (error) {
      notify("Échec de la régénération.", "error");
    } finally {
      setRegenerating(false);
    }
  }

  async function createWeek(event) {
    event.preventDefault();
    if (!window.confirm("Créer le planning de la semaine à partir du dernier snapshot disponible ?")) return;
    setCreatingWeek(true);
    try {
      const result = await client.generatePlanningWeek({ confirm: true });
      setMessage(`Semaine ${result.week_start} créée ou déjà existante.`);
      notify(`Semaine ${result.week_start} créée.`, "success");
      onGenerated?.();
    } catch (error) {
      notify("Échec de la création de la semaine.", "error");
    } finally {
      setCreatingWeek(false);
    }
  }

  if (!isSuperAdmin) {
    return (
      <section className="planning-state-block is-error" role="alert">
        <LockKeyhole size={24} aria-hidden="true" />
        <h2>Accès refusé</h2>
        <p>La gestion des règles métier est réservée au SUPER_ADMIN.</p>
      </section>
    );
  }

  return (
    <div className="planning-stack planning-rules-page">
      <TopProgress active={query.refreshing} label="Rafraîchissement des règles" />
      <PageHeader
        eyebrow="ADMINISTRATION SÉCURISÉE"
        title="Règles métier"
        description="Paramètres validés du moteur Planning, avec versionnement et traçabilité."
        icon={LockKeyhole}
        actions={<span className="pl-badge pl-badge--success"><ShieldCheck size={15} aria-hidden="true" />SUPER_ADMIN uniquement</span>}
        className="planning-rules-heading"
      />

      {query.loading && !query.data && (
        <div className="planning-stack" aria-busy="true"><SkeletonPanel height={180} /><SkeletonPanel height={260} /></div>
      )}
      {query.error && !query.data && (
        <div className="planning-state-block is-error" role="alert">
          <h3>Règles métier indisponibles</h3>
          <p>{query.error.message}</p>
          <div className="planning-state-actions"><button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button></div>
        </div>
      )}

      {data && formConfig && (
        <>
          <section className="planning-panel planning-rules-summary">
            <div>
              <span className="planning-eyebrow">VERSION ACTIVE</span>
              <h3>Version {data.active.version}</h3>
              <p>Dernière modification : {dateTime(data.active.created_at)} · commentaire : {data.active.comment || "Aucun commentaire"}</p>
            </div>
            <span className="pl-badge pl-badge--success"><CheckCircle2 size={15} aria-hidden="true" />Active</span>
          </section>

          <section className="planning-panel planning-rules-editor-panel">
            <div className="planning-section-heading">
              <div><span className="planning-eyebrow">CONFIGURATION CONTRÔLÉE</span><h3>Paramètres configurables</h3></div>
              {changed && <span className="pl-badge pl-badge--warning">Modifications non enregistrées</span>}
            </div>
            <label className="planning-rules-search">
              <Search size={16} aria-hidden="true" />
              <span className="planning-visually-hidden">Rechercher une règle</span>
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Rechercher par règle ou catégorie" />
            </label>
            <div className="planning-rules-sections">
              {filteredSections.map((section) => (
                <details key={section.key} open>
                  <summary><span>{section.title}</span><small>{section.description}</small></summary>
                  <div className="planning-rules-fields">
                    {section.key === "business-rules" && (
                      formConfig.business_rules?.repayment_rate_max_p1 == null
                      || formConfig.business_rules?.repayment_rate_max_p2 == null
                    ) && (
                      <p className="planning-rules-message" role="status">
                        Les seuils du taux courant ne sont pas encore définis. La règle reste désactivée jusqu’à leur validation explicite par un SUPER_ADMIN.
                      </p>
                    )}
                    {section.fields.map(([, label, group, key, type, min, max, unit]) => {
                      const currentValue = getPath(formConfig, group, key);
                      const previousValue = getPath(activeConfig, group, key);
                      const fieldChanged = valueChanged(currentValue, previousValue);
                      return (
                        <label className="planning-rule-field" key={`${section.key}-${key}`}>
                          <span>{label}{unit && <small>{unit}</small>}</span>
                          <input
                            type={type}
                            min={min}
                            max={max}
                            step={type === "number" ? "any" : undefined}
                            value={currentValue ?? ""}
                            onChange={(event) => updateField(group, key, type, event.target.value)}
                          />
                          {fieldChanged && <em>Valeur active : {displayValue(previousValue)}</em>}
                        </label>
                      );
                    })}
                    {section.key === "par" && (
                      <div className="planning-par-bands">
                        {(formConfig.par_bands || []).map((band, index) => (
                          <label className="planning-rule-field" key={`${band.label}-${index}`}>
                            <span>{band.label}<small>{index === formConfig.par_bands.length - 1 ? "borne ouverte" : "jours maximum"}</small></span>
                            <input type="number" min="0" value={band.max ?? ""} disabled={index === formConfig.par_bands.length - 1} onChange={(event) => updateBand(index, event.target.value)} />
                            <em>Code technique conservé pour les historiques</em>
                          </label>
                        ))}
                      </div>
                    )}
                  </div>
                </details>
              ))}
            </div>
            <div className="planning-rules-actions">
              <label>
                Motif de modification
                <input value={comment} onChange={(event) => setComment(event.target.value)} maxLength={500} placeholder="Pourquoi cette évolution est-elle nécessaire ?" />
              </label>
              <div>
                <button type="button" className="planning-button secondary" onClick={resetForm} disabled={!changed && !comment}><Undo2 size={14} aria-hidden="true" />Annuler</button>
                <button type="button" className={`planning-button${busy ? " is-busy" : ""}`} onClick={save} disabled={busy || !changed} aria-busy={busy ? "true" : "false"}><Save size={14} aria-hidden="true" />{busy ? "Enregistrement…" : "Enregistrer les modifications"}</button>
              </div>
            </div>
            {message && <p role="status" className="planning-rules-message">{message}</p>}
          </section>

          <section className="planning-panel">
            <div className="planning-section-heading"><div><span className="planning-eyebrow">RÈGLES PROTÉGÉES</span><h3>Paramètres non modifiables ici</h3></div></div>
            <div className="planning-protected-rules">
              {PROTECTED_SECTIONS.map(([title, description]) => <article key={title}><LockKeyhole size={17} aria-hidden="true" /><div><strong>{title}</strong><p>{description}</p></div></article>)}
            </div>
          </section>

          <section className="planning-panel">
            <div className="planning-section-heading"><div><span className="planning-eyebrow">TRAÇABILITÉ</span><h3>Historique des modifications</h3></div><span className="planning-section-caption">{data.audit?.length || data.versions?.length || 0} entrée(s)</span></div>
            <div className="planning-rule-audit-list">
              {(data.audit || []).length ? data.audit.map((entry) => (
                <article key={entry.id}><div><strong>{entry.operation === "CREATE" ? "Création" : "Modification"} · version {entry.rule_config_id ?? "—"}</strong><p>{dateTime(entry.created_at)} · {entry.changed_by_name || entry.changed_by_email || `SUPER_ADMIN #${entry.changed_by_user_id || "?"}`}</p></div><span>{entry.comment || "Sans commentaire"}</span></article>
              )) : <p className="planning-muted">Aucune modification enregistrée depuis la mise en place de l’audit.</p>}
            </div>
          </section>

          <section className="planning-panel">
            <div className="planning-section-heading"><div><span className="planning-eyebrow">ADMINISTRATION</span><h3>Application de la configuration</h3></div></div>
            <p>La modification crée une nouvelle version. Les missions et historiques existants ne sont pas recalculés automatiquement.</p>
            <div className="planning-inline-form">
              <button type="button" className={`planning-button secondary${regenerating ? " is-busy" : ""}`} onClick={regenerate} disabled={regenerating}><RefreshCw size={14} aria-hidden="true" />{regenerating ? "Régénération…" : "Régénérer avec cette version"}</button>
              <form className="planning-inline-form" onSubmit={createWeek}><button type="submit" className={`planning-button${creatingWeek ? " is-busy" : ""}`} disabled={creatingWeek}><CalendarPlus size={14} aria-hidden="true" />{creatingWeek ? "Création…" : "Créer la semaine"}</button></form>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
