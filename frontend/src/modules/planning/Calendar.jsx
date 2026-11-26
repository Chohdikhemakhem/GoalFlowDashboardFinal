import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CalendarDays, CalendarPlus, ChevronRight, Download, Search } from "lucide-react";
import { api } from "../../api";
import PriorityBadge from "./components/PriorityBadge";
import { EvolutionValue } from "./components/ui/KpiCard";
import DataTable from "./components/ui/DataTable";
import TopProgress from "./components/ui/TopProgress";
import PageHeader from "./components/ui/PageHeader";
import { SkeletonPanel } from "./components/ui/Skeleton";
import usePlanningQuery from "./hooks/usePlanningQuery";

const PRIORITY_ORDER = { P1: 1, P2: 2, P3: 3, P4: 4, P5: 5 };
const PRIORITY_KEYS = ["P1", "P2", "P3", "P4", "P5"];
const LIST_CHUNK = 100;
const AUTOSCROLL_EDGE = 44;

function dayLabel(value, options = { weekday: "long", day: "numeric", month: "short" }) {
  return new Date(`${value}T00:00:00Z`).toLocaleDateString("fr-FR", { ...options, timeZone: "UTC" });
}

function priorityRank(value) {
  return PRIORITY_ORDER[value] ?? 9;
}

function autoScroll(event, scrollSelector) {
  const host = event.currentTarget;
  const node = scrollSelector ? host.querySelector(scrollSelector) : host;
  if (!node) return;
  const rect = node.getBoundingClientRect();
  const offset = event.clientY - rect.top;
  if (offset < AUTOSCROLL_EDGE) {
    node.scrollTop = Math.max(0, node.scrollTop - Math.ceil((AUTOSCROLL_EDGE - offset) / 3));
  } else if (offset > rect.height - AUTOSCROLL_EDGE) {
    node.scrollTop += Math.ceil((offset - (rect.height - AUTOSCROLL_EDGE)) / 3);
  }
}

export default function Calendar({ api: apiProp, user, weekStart, month, onOpen, onOpenVisitPlanner, notify, money }) {
  const client = apiProp || api;
  const [team, setTeam] = useState([]);
  const [busy, setBusy] = useState(false);
  const [dropTarget, setDropTarget] = useState("");
  const [agent, setAgent] = useState("");
  const [listSearch, setListSearch] = useState("");
  const [priorityFilter, setPriorityFilter] = useState("");
  const [sortBy, setSortBy] = useState("priority");
  const [collapsed, setCollapsed] = useState(() => new Set());
  const [shownCount, setShownCount] = useState(LIST_CHUNK);
  const listBodyRef = useRef(null);
  const savedScroll = useRef(null);

  const hierarchical = user?.role !== "portfolio_manager";

  const queryParams = useMemo(() => {
    const entries = Object.entries({ week_start: weekStart, month, agent });
    return Object.fromEntries(entries.filter(([, value]) => value !== "" && value != null));
  }, [weekStart, month, agent]);

  const query = usePlanningQuery(
    useCallback((params, signal) => client.planningCalendar(params, { signal }), [client]),
    queryParams,
  );

  const teamQuery = usePlanningQuery(
    useCallback((params, signal) => client.planningCalendarTeam(params, { signal }), [client]),
    useMemo(() => (weekStart ? { week_start: weekStart } : {}), [weekStart]),
    { enabled: hierarchical },
  );

  useEffect(() => { setAgent(""); }, [weekStart, month, user?.role]);

  const data = query.data;
  const days = data?.week?.working_days || [];
  const capacity = Number(data?.daily_capacity) || 15;
  const currentMonth = new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Tunis" }).slice(0, 7);
  const isEditable = data?.week?.status === "OPEN" && !data?.week?.read_only && data?.month === currentMonth && user?.role === "portfolio_manager";

  useEffect(() => {
    if (hierarchical) {
      setTeam(teamQuery.data?.agents || []);
    } else {
      setTeam([]);
    }
  }, [hierarchical, teamQuery.data]);

  const placed = useMemo(() => data?.jours?.flatMap((day) => day.cartes || []) || [], [data]);
  const visitsByDate = useMemo(() => (data?.visits || []).reduce((result, visit) => {
    (result[visit.action_date] ||= []).push(visit);
    return result;
  }, {}), [data?.visits]);
  const selectedUnplanned = data?.selected_unplanned || [];

  // Liste « à planifier » : recherche, filtre de priorité, tri, regroupement P1 → P5.
  const searchTerm = listSearch.trim().toLowerCase();
  const unplanned = data?.liste || [];
  const filtered = useMemo(() => {
    const matches = unplanned.filter((item) => {
      if (priorityFilter && item.priority_planned !== priorityFilter) return false;
      if (!searchTerm) return true;
      return [item.client_name, item.contract_no, item.agent_name, item.recommended_action]
        .some((field) => (field || "").toLowerCase().includes(searchTerm));
    });
    const sorted = [...matches];
    if (sortBy === "score") sorted.sort((a, b) => (b.final_score_planned ?? 0) - (a.final_score_planned ?? 0));
    else if (sortBy === "client") sorted.sort((a, b) => (a.client_name || "").localeCompare(b.client_name || "", "fr"));
    else sorted.sort((a, b) => priorityRank(a.priority_planned) - priorityRank(b.priority_planned) || (b.final_score_planned ?? 0) - (a.final_score_planned ?? 0));
    return sorted;
  }, [unplanned, priorityFilter, searchTerm, sortBy]);

  const groups = useMemo(() => {
    const byPriority = new Map(PRIORITY_KEYS.map((key) => [key, []]));
    for (const item of filtered) {
      const key = PRIORITY_ORDER[item.priority_planned] ? item.priority_planned : "Autre";
      if (!byPriority.has(key)) byPriority.set(key, []);
      byPriority.get(key).push(item);
    }
    return [...byPriority.entries()]
      .filter(([, items]) => items.length > 0)
      .sort((left, right) => priorityRank(left[0]) - priorityRank(right[0]));
  }, [filtered]);

  // Conservation de la position de défilement de la liste (dépôt et actualisation).
  useEffect(() => {
    setShownCount(LIST_CHUNK);
  }, [listSearch, priorityFilter, sortBy]);

  useEffect(() => {
    if (savedScroll.current != null && listBodyRef.current) {
      listBodyRef.current.scrollTop = savedScroll.current;
      savedScroll.current = null;
    }
  }, [data]);

  async function schedule(item, target) {
    if (!isEditable || busy) return;
    const expected = item.scheduled_date || null;
    savedScroll.current = listBodyRef.current?.scrollTop ?? null;
    setBusy(true);
    setDataOptimistically(item, target);
    try {
      let weekItem = item;
      if (item.weekly_item === false) {
        const selection = await client.selectPlanningMonthItem({
          planning_item_id: item.planning_item_id || item.id,
          month: data.month,
        });
        weekItem = selection.item;
      }
      const result = await client.schedulePlanningWeekItem({
        week_item_id: weekItem.id,
        expected_scheduled_date: weekItem.scheduled_date || expected,
        scheduled_date: target || null,
      });
      if (result.capacity_warning) {
        notify(`Capacité journalière dépassée (${result.daily_capacity} dossiers).`, "error");
      } else {
        notify("Placement mis à jour.", "success");
      }
      query.refresh();
    } catch (error) {
      notify("Échec du placement, affichage rétabli depuis le serveur.", "error");
      query.refresh();
    } finally {
      setBusy(false);
      setDropTarget("");
    }
  }

  // Optimistic local update (le rafraîchissement serveur reste la source de vérité).
  function setDataOptimistically(item, target) {
    query.setData?.((current) => {
      if (!current) return current;
      const liste = current.liste.filter((entry) => entry.id !== item.id);
      const selected_unplanned = (current.selected_unplanned || []).filter((entry) => entry.id !== item.id);
      const jours = current.jours.map((day) => ({
        ...day,
        cartes: day.cartes.filter((carte) => carte.id !== item.id),
      }));
      if (target) {
        const destination = jours.find((day) => day.date === target);
        if (destination) destination.cartes = [...destination.cartes, { ...item, scheduled_date: target }];
      } else {
        selected_unplanned.push({ ...item, scheduled_date: null, weekly_item: true });
      }
      return { ...current, liste, selected_unplanned, jours };
    });
  }

  function onDragStart(event, item) {
    event.dataTransfer.setData("text/plain", String(item.id));
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setDragImage(event.currentTarget, 16, 16);
  }

  function resolveItem(id) {
    return [...(data?.liste || []), ...selectedUnplanned, ...placed].find((entry) => entry.id === Number(id));
  }

  function onDrop(event, target) {
    event.preventDefault();
    setDropTarget("");
    const item = resolveItem(event.dataTransfer.getData("text/plain"));
    if (!item || !isEditable || item.locked) {
      notify("Dépôt refusé : ce dossier ne peut pas être déplacé ici.", "error");
      return;
    }
    if (busy) {
      notify("Dépôt refusé : une mise à jour est déjà en cours.", "error");
      return;
    }
    schedule(item, target);
  }

  const card = (item, { compact = false } = {}) => (
    <article
      key={item.id}
      className={`planning-calendar-card${compact ? " is-compact" : ""}${item.locked ? " is-locked" : ""}`}
      draggable={isEditable && !item.locked}
      onDragStart={(event) => onDragStart(event, item)}
      aria-label={`${item.priority_planned || "Priorité non renseignée"} · ${item.client_name || item.contract_no}`}
    >
      <div className="planning-card-title">
        <PriorityBadge value={item.priority_planned} />
        <strong>{item.client_name || "Client non renseigné"}</strong>
        {compact && (
          <span className={`planning-state state-${item.display_status?.toLowerCase()}`}>
            {item.locked ? "🔒 " : ""}
            {item.display_status === "NON_REALISE" ? "Non réalisé" : item.display_status === "FAIT" ? "Fait" : "À faire"}
          </span>
        )}
        {compact && isEditable && !item.locked && (
          <details className="planning-calendar-card-actions">
            <summary>Planifier…</summary>
            {item.weekly_item !== false && !data.week.read_only && data.week.status === "OPEN" && (
              <button
                type="button"
                className="planning-button secondary"
                onClick={() => onOpen?.({ ...item, snapshot_date: data.week.baseline_snapshot_date, weekly_item: true })}
              >
                Enregistrer une action
              </button>
            )}
            <label>
              Jour
              <select
                aria-label={`Planifier ${item.contract_no}`}
                value={item.scheduled_date || ""}
                onChange={(event) => schedule(item, event.target.value || null)}
              >
                <option value="">Dans la liste</option>
                {days.map((day) => (
                  <option
                    key={day}
                    value={day}
                    disabled={day < new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Tunis" })}
                  >
                    {dayLabel(day, { weekday: "short", day: "numeric", month: "short" })}
                  </option>
                ))}
              </select>
            </label>
          </details>
        )}
      </div>
      {compact ? (
        <>
          <span>Contrat {item.contract_no} · {item.recommended_action || "Action recommandée non renseignée"}</span>
          <span>GLP {item.current_glp ?? "—"}</span>
          <EvolutionValue evolution={item.comparison?.glp} formatValue={(value) => `${money(value)} DT`} />
        </>
      ) : (
        <>
          <span>Contrat {item.contract_no}</span>
          <span>{item.recommended_action || "Action recommandée non renseignée"}</span>
          <span>GLP {item.current_glp ?? "—"}</span>
          <EvolutionValue evolution={item.comparison?.glp} formatValue={(value) => `${money(value)} DT`} />
        </>
      )}
      {!compact && (
        <span className={`planning-state state-${item.display_status?.toLowerCase()}`}>
          {item.locked ? "🔒 " : ""}
          {item.display_status === "NON_REALISE" ? "Non réalisé" : item.display_status === "FAIT" ? "Fait" : "À faire"}
        </span>
      )}
      {!compact && item.weekly_item !== false && !data.week.read_only && data.week.status === "OPEN" && (
        <button
          type="button"
          className="planning-button secondary"
          onClick={() => onOpen?.({ ...item, snapshot_date: data.week.baseline_snapshot_date, weekly_item: true })}
        >
          Enregistrer une action
        </button>
      )}
      {isEditable && !item.locked && !compact && (
        <div className="planning-calendar-controls">
          <label>
            Planifier…
            <select
              aria-label={`Planifier ${item.contract_no}`}
              value={item.scheduled_date || ""}
              onChange={(event) => schedule(item, event.target.value || null)}
            >
              <option value="">Dans la liste</option>
              {days.map((day) => (
                <option
                  key={day}
                  value={day}
                  disabled={day < new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Tunis" })}
                >
                  {dayLabel(day, { weekday: "short", day: "numeric", month: "short" })}
                </option>
              ))}
            </select>
          </label>
          {item.scheduled_date && (
            <button type="button" className="planning-button secondary" onClick={() => schedule(item, null)}>
              Remettre dans la liste
            </button>
          )}
        </div>
      )}
    </article>
  );

  const visitCard = (visit) => (
    <article key={`visit-${visit.id}`} className="planning-calendar-card is-visit" aria-label={`${visit.visit_type || "PROSPECTION"} · ${visit.action_type}`}>
      <div className="planning-card-title"><strong>{visit.client_name || "Prospect non renseigné"}</strong><span className="pl-badge pl-badge--info">{visit.visit_type === "EVALUATION" ? "Évaluation" : "Prospection"}</span></div>
      <span>Action : {visit.action_type === "CONTACTER" ? "Contacter" : "Visiter"}</span>
      <span>GP : {visit.agent_name}</span>
      {visit.travel_address && <span>{visit.travel_address}</span>}
      <button type="button" className="planning-button secondary" onClick={onOpenVisitPlanner}>Ouvrir le sous-module</button>
    </article>
  );

  if (query.loading && !query.data) {
    return (
      <div className="planning-stack" aria-busy="true">
        <TopProgress active label="Chargement du calendrier" />
        <div className={`planning-calendar-layout${hierarchical ? " is-hierarchical-loading" : ""}`}>
          {!hierarchical && (
            <section className="planning-panel planning-calendar-list" aria-label="Chargement des dossiers à planifier">
              <div className="planning-calendar-list-header">
                <SkeletonPanel height={28} />
                <SkeletonPanel height={36} />
              </div>
              <div className="planning-calendar-list-body">
                {Array.from({ length: 4 }, (_, index) => <SkeletonPanel key={index} height={72} />)}
              </div>
            </section>
          )}
          <div className="planning-calendar-grid" aria-hidden="true" style={{ "--planning-calendar-days": 5 }}>
            {Array.from({ length: 5 }, (_, index) => <SkeletonPanel key={index} height={180} />)}
          </div>
        </div>
      </div>
    );
  }

  if (data && !data.week) {
    const fallbackDate = weekStart
      ? `${weekStart.slice(0, 4)}-${weekStart.slice(5, 7)}-${String(Number(weekStart.slice(8, 10)) - 2).padStart(2, "0")}`
      : null;
    return (
      <div className="planning-stack">
        <TopProgress active={query.refreshing} label="Rafraîchissement du calendrier" />
        {query.error && (
          <div className="planning-error" role="alert">
            <div>
              <strong>Une erreur est survenue.</strong>
              <p style={{ margin: "4px 0 0" }}>{query.error.message}</p>
            </div>
            <button className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        )}
        <div className="planning-state-block" role="status">
          <h3>Planning en attente</h3>
          <p>
            Planning en attente du MCR du samedi{" "}
            {fallbackDate ? dayLabel(fallbackDate, { day: "2-digit", month: "2-digit", year: "numeric" }) : "attendu"}.
          </p>
        </div>
      </div>
    );
  }

  if (query.error && !query.data) {
    return (
      <div className="planning-stack">
        <div className="planning-state-block is-error" role="alert">
          <h3>Calendrier indisponible</h3>
          <p>{query.error.message}</p>
          <div className="planning-state-actions">
            <button type="button" className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
          </div>
        </div>
      </div>
    );
  }

  const week = data.week;
  const baselineText = week.baseline_is_exact === false
    ? `Base : MCR du ${dayLabel(week.baseline_snapshot_date, { day: "2-digit", month: "2-digit", year: "numeric" })} au lieu du ${dayLabel(week.baseline_requested_date, { day: "2-digit", month: "2-digit", year: "numeric" })}`
    : week.baseline_is_exact === true
      ? `Base : MCR du ${dayLabel(week.baseline_snapshot_date, { day: "2-digit", month: "2-digit", year: "numeric" })}`
      : `Base MCR du ${dayLabel(week.baseline_snapshot_date, { day: "2-digit", month: "2-digit", year: "numeric" })} à exactitude historique inconnue`;

  const agentNames = team.map((entry) => entry.agent_name).sort((left, right) => left.localeCompare(right, "fr"));

  const teamColumns = [
    { key: "agent_name", label: "DAO", width: 200, pinned: true },
    { key: "agency_name", label: "Agence", width: 220, pinned: true },
    ...days.map((day) => ({
      key: day,
      label: dayLabel(day, { weekday: "short", day: "numeric" }),
      width: 110,
      align: "right",
      render: (value, row) => `${row.daily?.[day]?.planned || 0} / ${row.daily?.[day]?.done || 0}`,
    })),
    {
      key: "planning_rate",
      label: "Taux planifié",
      width: 130,
      align: "right",
      render: (value) => (value == null ? "—" : `${value.toFixed(1)} %`),
    },
    {
      key: "completion_rate",
      label: "Taux réalisé",
      width: 130,
      align: "right",
      render: (value) => (value == null ? "—" : `${value.toFixed(1)} %`),
    },
  ];

  const toggleGroup = (priority) => {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(priority)) next.delete(priority);
      else next.add(priority);
      return next;
    });
  };

  let remaining = shownCount;
  const visibleGroups = groups.map(([priority, items]) => {
    const slice = items.slice(0, Math.max(0, remaining));
    remaining -= slice.length;
    return [priority, slice, items.length];
  }).filter(([, slice]) => slice.length > 0);

  const hiddenCount = Math.max(0, filtered.length - shownCount);
  const isFiltered = Boolean(priorityFilter || searchTerm);

  return (
    <div className="planning-stack">
      <TopProgress active={query.refreshing || busy} label={busy ? "Mise à jour du placement" : "Rafraîchissement du calendrier"} />

      <PageHeader
        eyebrow="PLANNING OPÉRATIONNEL"
        title="Calendrier"
        description="Organisez les dossiers par journée et consultez immédiatement leur priorité et leur état."
        icon={CalendarDays}
        meta={<>
          <span className="pl-badge pl-badge--info">{dayLabel(week.week_start, { day: "2-digit", month: "short" })} → {dayLabel(week.week_end, { day: "2-digit", month: "short", year: "numeric" })}</span>
          <span className="pl-badge pl-badge--success">Actions du mois {data.month?.split("-").reverse().join("/")}</span>
          <span className="pl-badge pl-badge--neutral">{baselineText}</span>
        </>}
        actions={user?.role === "portfolio_manager" ? <button type="button" className="planning-button secondary" onClick={onOpenVisitPlanner}><CalendarPlus size={14} />Planifier prospection / évaluation</button> : null}
      />

      <div className="planning-calendar-legend" aria-label="Légende des statuts">
        <span><i className="is-todo" aria-hidden="true" />À faire</span>
        <span><i className="is-done" aria-hidden="true" />Fait</span>
        <span><i className="is-overdue" aria-hidden="true" />Non réalisé</span>
        {isEditable && <span className="planning-calendar-legend-help">Glissez un dossier vers un jour ou utilisez « Planifier… ».</span>}
      </div>

      {query.error && (
        <div className="planning-error" role="alert">
          <div>
            <strong>Le rafraîchissement a échoué.</strong>
            <p style={{ margin: "4px 0 0" }}>{query.error.message} Les données affichées restent disponibles.</p>
          </div>
          <button className="planning-button secondary" onClick={query.refresh}>Réessayer</button>
        </div>
      )}

      {hierarchical && (
        <>
          <h3>Vue équipe à consultation</h3>
          <DataTable
            columns={teamColumns}
            rows={team}
            rowKey="agent_name"
            loading={teamQuery.loading}
            refreshing={teamQuery.refreshing}
            error={null}
            ariaLabel="Vue équipe"
            storageKey="calendar-team"
            skeletonRows={6}
            onRowClick={(row) => setAgent(row.agent_name)}
            selectedKey={agent}
            emptyTitle="Aucun calendrier"
            emptyMessage="Aucun calendrier dans ce périmètre."
          />
          <p className="planning-muted">Taux planifié = placés / dossiers du planning. Taux réalisé = traités / dossiers du planning, même sans placement.</p>
          <label>
            Calendrier détaillé d'un agent
            <select value={agent} onChange={(event) => setAgent(event.target.value)}>
              <option value="">Choisir un agent</option>
              {agentNames.map((name) => <option key={name}>{name}</option>)}
            </select>
          </label>
        </>
      )}

      {isEditable && (
        <p className="planning-muted">Glissez un dossier vers un jour, déplacez-le ou ramenez-le dans la liste. Le menu « Planifier… » fonctionne au clavier et sur écran tactile.</p>
      )}

      {isEditable && selectedUnplanned.length > 0 && (
        <section className="planning-panel planning-calendar-selected" aria-label="Actions sélectionnées à positionner">
          <div className="planning-calendar-list-title">
            <h3>Sélectionnées cette semaine · à positionner</h3>
            <span className="planning-calendar-list-count">{selectedUnplanned.length} dossier{selectedUnplanned.length > 1 ? "s" : ""}</span>
          </div>
          <div className="planning-calendar-selected-grid">
            {selectedUnplanned.map((item) => card(item, { compact: true }))}
          </div>
        </section>
      )}

      {(isEditable || !hierarchical || agent) && <div className="planning-calendar-layout">
        {isEditable && (
          <section
            className={`planning-panel planning-calendar-list ${dropTarget === "list" ? "drop-target" : ""}`}
            aria-label="Dossiers à planifier"
          >
            <div className="planning-calendar-list-header">
              <div className="planning-calendar-list-title">
                <h3>À planifier</h3>
                <span className="planning-calendar-list-count" aria-live="polite">
                  {isFiltered ? `${filtered.length} sur ${unplanned.length} dossier${unplanned.length > 1 ? "s" : ""} à planifier` : `${unplanned.length} dossier${unplanned.length > 1 ? "s" : ""} à planifier`}
                </span>
              </div>
              <div className="planning-calendar-list-tools">
                <input
                  type="search"
                  value={listSearch}
                  onChange={(event) => setListSearch(event.target.value)}
                  placeholder="Rechercher (client, contrat, DAO)…"
                  aria-label="Rechercher dans les dossiers à planifier"
                />
                <select value={priorityFilter} onChange={(event) => setPriorityFilter(event.target.value)} aria-label="Filtrer par priorité">
                  <option value="">Toutes les priorités</option>
                  {PRIORITY_KEYS.map((priority) => <option key={priority} value={priority}>{priority}</option>)}
                </select>
                <select value={sortBy} onChange={(event) => setSortBy(event.target.value)} aria-label="Trier la liste">
                  <option value="priority">Priorité (P1 → P5)</option>
                  <option value="score">Score décroissant</option>
                  <option value="client">Client (A → Z)</option>
                </select>
              </div>
            </div>
            <div
              ref={listBodyRef}
              className="planning-calendar-list-body"
              onScroll={(event) => { savedScroll.current = event.currentTarget.scrollTop; }}
              onDragOver={(event) => { if (isEditable) { event.preventDefault(); setDropTarget("list"); autoScroll(event); } }}
              onDragLeave={() => setDropTarget("")}
              onDrop={(event) => onDrop(event, null)}
            >
              {visibleGroups.map(([priority, items, total]) => (
                <div key={priority} className="planning-calendar-group">
                  <button
                    type="button"
                    className="planning-calendar-group-header"
                    aria-expanded={!collapsed.has(priority)}
                    onClick={() => toggleGroup(priority)}
                  >
                    <ChevronRight size={13} aria-hidden="true" />
                    <PriorityBadge value={priority} />
                    <span>{priority === "Autre" ? "Priorité non renseignée" : `Priorité ${priority}`}</span>
                    <span className="planning-calendar-group-count">{total} dossier{total > 1 ? "s" : ""}</span>
                  </button>
                  {!collapsed.has(priority) && (
                    <div className="planning-calendar-group-body">
                      {items.map((item) => card(item, { compact: true }))}
                    </div>
                  )}
                </div>
              ))}
              {!filtered.length && (
                <p className="planning-empty">
                  {isFiltered ? "Aucun dossier ne correspond aux critères." : "Aucune action mensuelle sans réalisation n'est disponible."}
                </p>
              )}
            </div>
            {hiddenCount > 0 && (
              <div className="planning-calendar-list-footer">
                <button
                  type="button"
                  className="planning-button secondary"
                  onClick={() => setShownCount((value) => value + LIST_CHUNK)}
                >
                  Afficher plus (encore {hiddenCount} dossier{hiddenCount > 1 ? "s" : ""})
                </button>
              </div>
            )}
          </section>
        )}
        {(isEditable || !hierarchical || agent) && (
          <div
            className="planning-calendar-grid"
            role="group"
            aria-label="Calendrier hebdomadaire"
            style={{ "--planning-calendar-days": Math.max(days.length, 1) }}
          >
            {days.map((day) => {
              const cards = data.jours.find((entry) => entry.date === day)?.cartes || [];
              const visits = visitsByDate[day] || [];
              const overCapacity = cards.length + visits.length > capacity;
              return (
                <section
                  key={day}
                  className={`planning-calendar-day ${dropTarget === day ? "drop-target" : ""}`}
                  onDragOver={(event) => {
                    if (!isEditable) return;
                    event.preventDefault();
                    setDropTarget(day);
                    autoScroll(event, ".planning-calendar-day-cards");
                  }}
                  onDragLeave={() => setDropTarget("")}
                  onDrop={(event) => isEditable && onDrop(event, day)}
                >
                  <div className="planning-calendar-day-head">
                    <h4>{dayLabel(day, { weekday: "short", day: "numeric", month: "short" })}</h4>
                    <span className="planning-calendar-day-count">{cards.length + visits.length} carte{cards.length + visits.length > 1 ? "s" : ""}</span>
                  </div>
                  <div className="planning-calendar-day-cards">
                    {cards.map(card)}
                    {visits.map(visitCard)}
                    {!cards.length && !visits.length && <p className="planning-muted">Déposer un dossier ici</p>}
                  </div>
                  {overCapacity && (
                    <p className="planning-calendar-capacity" role="status">
                      Capacité journalière dépassée : {cards.length + visits.length} / {capacity} actions
                    </p>
                  )}
                </section>
              );
            })}
          </div>
        )}
      </div>}

      {!isEditable && agent && <p className="planning-muted">Calendrier de {agent} à consultation seule.</p>}
      {!isEditable && !agent && <p className="planning-muted">Sélectionnez un agent pour consulter son calendrier en détail.</p>}
    </div>
  );
}
