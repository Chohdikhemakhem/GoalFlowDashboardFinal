import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { useRef } from "react";
import { Activity, CalendarDays, ChevronLeft, ChevronRight, ClipboardList, FileText, Gauge, History, ListChecks, MapPinned, Settings, ShieldCheck, UserRoundSearch } from "lucide-react";
import CreditDetail from "./CreditDetail";
import ActionForm from "./ActionForm";
import { useSessionState } from "./hooks/useSessionState";
import { useToasts, ToastHost } from "./components/ui/Toast";
import TopProgress from "./components/ui/TopProgress";
import Spinner from "./components/ui/Spinner";
import PlanningDensityContext from "./components/ui/PlanningDensityContext";
import "./planning.css";

const WeeklyDashboardSummary = lazy(() => import("./WeeklyDashboardSummary"));
const MonthlyPlanning = lazy(() => import("./MonthlyPlanning"));
const Calendar = lazy(() => import("./Calendar"));
const ActionsJournal = lazy(() => import("./ActionsJournal"));
const CreditHistory = lazy(() => import("./CreditHistory"));
const DaoAnalysis = lazy(() => import("./DaoAnalysis"));
const RulesPage = lazy(() => import("./RulesPage"));
const RuleTests = lazy(() => import("./RuleTests"));
const AlertSettings = lazy(() => import("./AlertSettings"));
const MissionOrders = lazy(() => import("./MissionOrders"));
const ProspectionTrips = lazy(() => import("./ProspectionTrips"));

const TABS = [
  ["dashboard", "Tableau de bord", Gauge],
  ["week", "Vue Global", ClipboardList],
  ["calendar", "Planning hebdomadaire", CalendarDays],
  ["actions", "Actions DAO", ListChecks],
  ["prospection", "Prospection et évaluation", MapPinned],
  ["mission-orders", "Ordres de mission", FileText],
  ["history", "Historique", History],
  ["dao", "Analyse DAO", UserRoundSearch],
  ["rules", "Règles métier", Settings],
  ["alert-settings", "Paramètres d’alertes", Settings],
  ["tests", "Contrôle des règles", ShieldCheck],
];

// Presentation-only grouping: each retained screen stays under its owning
// workspace without recreating a global secondary navigation bar.
const WORKSPACES = [
  { key: "overview", label: "Tableau de bord", icon: Gauge, tabs: ["dashboard"] },
  { key: "operations", label: "Planning opérationnel", icon: ClipboardList, tabs: ["week", "calendar", "prospection"] },
  { key: "actions", label: "Suivi des actions", icon: ListChecks, tabs: ["actions"], relatedTabs: ["history", "dao"] },
  { key: "orders", label: "Ordres de mission", icon: FileText, tabs: ["mission-orders"] },
  { key: "rules", label: "Règles métier", icon: Settings, tabs: ["rules", "alert-settings", "tests"] },
];

const TAB_SUSPENSE_LABEL = {
  dashboard: "Chargement du tableau de bord…",
  week: "Chargement du planning mensuel…",
  calendar: "Chargement du planning hebdomadaire…",
  actions: "Chargement du journal des actions…",
  prospection: "Chargement des déplacements de prospection…",
  "mission-orders": "Chargement des ordres de mission…",
  history: "Chargement de l'historique…",
  dao: "Chargement de l'analyse DAO…",
  rules: "Chargement des règles…",
  "alert-settings": "Chargement des paramètres d’alertes…",
  tests: "Chargement du contrôle des règles…",
};
const PROSPECTION_VIEWER_ROLES = new Set(["super_admin", "admin", "regional_manager_nord", "regional_manager_sud", "agency_manager", "portfolio_manager"]);

function formatDate(value, options = {}) {
  if (!value) return "—";
  const match = String(value).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!match) return "—";
  if (!Object.keys(options).length) return `${match[3]}/${match[2]}/${match[1]}`;
  return new Intl.DateTimeFormat("fr-FR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    timeZone: "Africa/Tunis",
    ...options,
  }).format(new Date(Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]), 12)));
}

function formatWeekDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("fr-FR", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "Africa/Tunis",
  }).format(new Date(`${value}T00:00:00`)).replace(".", "");
}

function WeekSelector({ weeks, weekStart, onChange }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const rootRef = useRef(null);
  const selectedIndex = weeks.findIndex((week) => week.week_start === weekStart);
  const selected = selectedIndex >= 0 ? weeks[selectedIndex] : weeks[0];

  useEffect(() => {
    if (!menuOpen) return undefined;
    const closeOnOutsideClick = (event) => {
      if (!rootRef.current?.contains(event.target)) setMenuOpen(false);
    };
    const closeOnEscape = (event) => {
      if (event.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [menuOpen]);

  const move = (offset) => {
    if (!weeks.length) return;
    const nextIndex = Math.min(weeks.length - 1, Math.max(0, (selectedIndex < 0 ? 0 : selectedIndex) + offset));
    onChange(weeks[nextIndex].week_start);
  };

  return (
    <div className="planning-week-picker" ref={rootRef}>
      <div className="planning-week-pill" aria-label="Sélection de la semaine">
        <button type="button" className="pl-btn pl-btn--ghost planning-week-arrow" onClick={() => move(-1)} aria-label="Semaine précédente">
          <ChevronLeft size={18} aria-hidden="true" />
        </button>
        <button
          type="button"
          className="planning-week-current"
          aria-haspopup="listbox"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((open) => !open)}
        >
          <CalendarDays size={17} aria-hidden="true" />
          <span>
            {selected ? `${formatWeekDate(selected.week_start)} → ${formatWeekDate(selected.week_end)}` : "Choisir une semaine"}
          </span>
        </button>
        <button type="button" className="pl-btn pl-btn--ghost planning-week-arrow" onClick={() => move(1)} aria-label="Semaine suivante">
          <ChevronRight size={18} aria-hidden="true" />
        </button>
      </div>
      {menuOpen && (
        <div className="planning-week-menu" role="listbox" aria-label="Semaines disponibles">
          {weeks.map((week) => (
            <button
              key={week.id}
              type="button"
              role="option"
              aria-selected={week.week_start === weekStart}
              className={week.week_start === weekStart ? "is-selected" : ""}
              onClick={() => {
                onChange(week.week_start);
                setMenuOpen(false);
              }}
            >
              <span>{formatWeekDate(week.week_start)} → {formatWeekDate(week.week_end)}</span>
              {week.status === "CLOSED" && <span className="planning-week-menu-status">Lecture seule</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function MonthSelector({ months, month, onChange }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const rootRef = useRef(null);
  const selectedIndex = months.findIndex((item) => item.month === month);
  const selected = selectedIndex >= 0 ? months[selectedIndex] : months[0];
  const monthLabel = (value) => {
    if (!/^\d{4}-\d{2}$/.test(value || "")) return "Choisir un mois";
    return new Intl.DateTimeFormat("fr-FR", { month: "long", year: "numeric", timeZone: "UTC" })
      .format(new Date(`${value}-01T12:00:00Z`));
  };

  useEffect(() => {
    if (!menuOpen) return undefined;
    const closeOnOutsideClick = (event) => { if (!rootRef.current?.contains(event.target)) setMenuOpen(false); };
    const closeOnEscape = (event) => { if (event.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", closeOnOutsideClick);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnOutsideClick);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [menuOpen]);

  const move = (offset) => {
    if (!months.length) return;
    const nextIndex = Math.min(months.length - 1, Math.max(0, (selectedIndex < 0 ? 0 : selectedIndex) + offset));
    onChange(months[nextIndex].month);
  };

  return (
    <div className="planning-week-picker" ref={rootRef}>
      <div className="planning-week-pill" aria-label="Sélection du mois">
        <button type="button" className="pl-btn pl-btn--ghost planning-week-arrow" onClick={() => move(1)} aria-label="Mois précédent"><ChevronLeft size={18} /></button>
        <button type="button" className="planning-week-current" aria-haspopup="listbox" aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>
          <CalendarDays size={17} /><span className="planning-month-label">{monthLabel(selected?.month)}</span>
        </button>
        <button type="button" className="pl-btn pl-btn--ghost planning-week-arrow" onClick={() => move(-1)} aria-label="Mois suivant"><ChevronRight size={18} /></button>
      </div>
      {menuOpen && (
        <div className="planning-week-menu" role="listbox" aria-label="Mois disponibles">
          {months.map((item) => (
            <button key={item.month} type="button" role="option" aria-selected={item.month === month} className={item.month === month ? "is-selected" : ""} onClick={() => { onChange(item.month); setMenuOpen(false); }}>
              <span>{monthLabel(item.month)}</span><span className="planning-week-menu-status">MCR du {formatDate(item.snapshot_date)}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function TabFallback({ label }) {
  return (
    <section className="planning-stack" aria-busy="true" aria-label={label}>
      <div className="planning-skeleton planning-skeleton-panel" style={{ height: 120 }} />
      <div className="planning-kpi-grid">
        {[0, 1, 2, 3, 4].map((index) => <div key={index} className="planning-skeleton planning-skeleton-kpi" />)}
      </div>
      <div className="planning-skeleton planning-skeleton-panel" />
      <p className="planning-muted" style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <Spinner size={14} label="" /> {label}
      </p>
    </section>
  );
}

export default function PlanningModule({ api, user, money, formatNumber, onNavigateImport }) {
  const [tab, setTab] = useSessionState("planning:tab", "dashboard");
  const [density, setDensity] = useSessionState("planning:density", "comfortable");
  const [weeks, setWeeks] = useState([]);
  const [weekStart, setWeekStart] = useSessionState("planning:week", "");
  const [months, setMonths] = useState([]);
  const [month, setMonth] = useSessionState("planning:month", "");
  const [journalVersion, setJournalVersion] = useState(0);
  const [reloadKey, setReloadKey] = useState(0);
  const [weeklyInitialFilters, setWeeklyInitialFilters] = useState({});
  const [selectedDao, setSelectedDao] = useState("");
  const [selected, setSelected] = useState(null);
  const [selectedContext, setSelectedContext] = useState(null);
  const [error, setError] = useState("");
  const [currentMcrStatus, setCurrentMcrStatus] = useState({ date: "", loading: false });
  const { toasts, push: notify, dismiss: dismissToast } = useToasts();
  const tabRefs = useRef({});

  useEffect(() => {
    api.planningWeeks({ limit: 200 })
      .then((response) => {
        const items = response.items || [];
        setWeeks(items);
        setWeekStart((current) => current || items[0]?.week_start || "");
      })
      .catch((e) => setError(e.message));
  }, [api, setWeekStart]);

  useEffect(() => {
    api.planningMonths()
      .then((response) => {
        const items = response.items || [];
        setMonths(items);
        setMonth((current) => items.some((item) => item.month === current) ? current : items[0]?.month || "");
      })
      .catch((e) => setError(e.message));
  }, [api, setMonth]);

  const openRow = useCallback((row, context) => {
    setSelected(row);
    setSelectedContext(context || null);
  }, []);

  const navigateSelected = useCallback((offset) => {
    setSelectedContext((context) => {
      if (!context?.rows?.length) return context;
      const nextIndex = context.index + offset;
      if (nextIndex < 0 || nextIndex >= context.rows.length) return context;
      setSelected(context.rows[nextIndex]);
      return { ...context, index: nextIndex };
    });
  }, []);

  const closeSelected = useCallback(() => {
    setSelected(null);
    setSelectedContext(null);
  }, []);

  const openWeeklyWithFilters = useCallback((nextFilters) => {
    setWeeklyInitialFilters(nextFilters || {});
    setTab("week");
  }, [setTab]);

  const openDaoAnalysis = useCallback((dao) => {
    setSelectedDao(dao || "");
    setTab("dao");
  }, [setTab]);

  const refresh = useCallback(() => {
    setJournalVersion((value) => value + 1);
  }, []);

  const canAccessRules = user?.role === "super_admin";
  const visibleTabs = TABS.filter(([key]) => {
    if (["rules", "alert-settings", "tests"].includes(key)) return canAccessRules;
    if (key === "prospection") return PROSPECTION_VIEWER_ROLES.has(user?.role);
    return true;
  });
  const visibleWorkspaces = WORKSPACES.filter((workspace) => workspace.key !== "rules" || canAccessRules);

  useEffect(() => {
    if (!visibleTabs.some(([key]) => key === tab)) setTab("dashboard");
  }, [visibleTabs, tab, setTab]);

  const activeTabMeta = visibleTabs.find(([key]) => key === tab) || visibleTabs[0];
  const activeWorkspace = visibleWorkspaces.find((workspace) => workspace.tabs.includes(tab) || workspace.relatedTabs?.includes(tab)) || visibleWorkspaces[0];
  const workspaceTabs = [...activeWorkspace.tabs, ...(activeWorkspace.relatedTabs || [])]
    .map((key) => visibleTabs.find(([tabKey]) => tabKey === key))
    .filter(Boolean);
  const activeIndex = visibleTabs.findIndex(([key]) => key === tab);
  const moveTab = (offset) => {
    const next = visibleTabs[(activeIndex + offset + visibleTabs.length) % visibleTabs.length];
    if (next) setTab(next[0]);
  };

  useEffect(() => {
    tabRefs.current[tab]?.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
  }, [tab]);

  const selectedWeek = weeks.find((week) => week.week_start === weekStart) || weeks[0];
  const selectedMonth = months.find((item) => item.month === month) || months[0];
  const baselineDate = tab === "week"
    ? selectedMonth?.snapshot_date
    : selectedWeek?.baseline_snapshot_date || selectedWeek?.baseline_requested_date;
  const currentDate = currentMcrStatus.date;
  const selectWorkspace = (workspace) => {
    const nextTab = workspace.tabs
      .map((key) => visibleTabs.find(([tabKey]) => tabKey === key))
      .find(Boolean);
    if (nextTab) setTab(nextTab[0]);
  };

  return (
    <PlanningDensityContext.Provider value={{ density, setDensity }}>
    <div className="planning-module" data-density={density}>
      <header className="pl-card planning-module-header">
        <div className="planning-module-heading">
          <div>
            <h1>Planning</h1>
            <p>Planification mensuelle et exécution hebdomadaire</p>
          </div>
          
        </div>
        <div className="planning-module-actions">
          {["week", "calendar"].includes(tab) && months.length > 0
            ? <MonthSelector months={months} month={month} onChange={setMonth} />
            : weeks.length > 0 && <WeekSelector weeks={weeks} weekStart={weekStart} onChange={setWeekStart} />}
          {user?.role === "super_admin" && onNavigateImport && (
            <button type="button" className="pl-btn pl-btn--secondary" onClick={onNavigateImport}>
              Ouvrir Importation
            </button>
          )}
        </div>
      </header>

      <div className="planning-context-line" aria-label="Contexte des données">
        <span className="pl-badge pl-badge--neutral"><ShieldCheck size={15} aria-hidden="true" />Base · MCR du samedi {formatDate(baselineDate)}</span>
        {!currentMcrStatus.loading && (
          <span className="pl-badge pl-badge--success"><Activity size={15} aria-hidden="true" />Situation actuelle · {currentDate ? `MCR du ${formatDate(currentDate)}` : "non disponible"}</span>
        )}
      </div>

      <nav className="planning-workspace-switcher" role="tablist" aria-label="Espaces du module Planning">
        {visibleWorkspaces.map((workspace) => {
          const Icon = workspace.icon;
          return (
            <button
              key={workspace.key}
              type="button"
              role="tab"
              aria-selected={activeWorkspace.key === workspace.key}
              className={activeWorkspace.key === workspace.key ? "active" : ""}
              onClick={() => selectWorkspace(workspace)}
            >
              <Icon size={17} aria-hidden="true" />
              <span>{workspace.label}</span>
            </button>
          );
        })}
      </nav>

      <div className="planning-tabs-shell">
      <div className="planning-tabs planning-workspace-tabs" role="tablist" aria-label={`Vues de ${activeWorkspace.label}`}>
        <button
          type="button"
          role="tab"
          aria-selected={false}
          aria-label="Onglet précédent"
          className="planning-tab-nav"
          onClick={() => moveTab(-1)}
        >
          <ChevronLeft size={16} aria-hidden="true" />
        </button>
        {workspaceTabs.map(([key, label, Icon]) => (
          <button
            key={key}
            ref={(node) => { tabRefs.current[key] = node; }}
            role="tab"
            id={`planning-tab-${key}`}
            aria-selected={tab === key}
            aria-controls={`planning-panel-${key}`}
            className={tab === key ? "active" : ""}
            tabIndex={tab === key ? 0 : -1}
            onClick={() => setTab(key)}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight") { event.preventDefault(); moveTab(1); }
              if (event.key === "ArrowLeft") { event.preventDefault(); moveTab(-1); }
            }}
          >
            <Icon size={16} aria-hidden="true" />
            {label}
          </button>
        ))}
        <button
          type="button"
          role="tab"
          aria-selected={false}
          aria-label="Onglet suivant"
          className="planning-tab-nav"
          onClick={() => moveTab(1)}
        >
          <ChevronRight size={16} aria-hidden="true" />
        </button>
      </div>
      </div>

      {error && (
        <div className="planning-error" role="alert">
          <div>
            <strong>Une erreur est survenue.</strong>
            <p style={{ margin: "4px 0 0" }}>{error}</p>
          </div>
          <span style={{ display: "flex", gap: 8 }}>
            <button className="planning-button secondary" onClick={() => setError("")}>Fermer</button>
          </span>
        </div>
      )}

      <div role="tabpanel" id={`planning-panel-${activeTabMeta?.[0] || tab}`} aria-labelledby={`planning-tab-${activeTabMeta?.[0] || tab}`}>
        {tab === "dashboard" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.dashboard} />}>
            <WeeklyDashboardSummary
              key={`dashboard-${reloadKey}`}
              api={api}
              weekStart={weekStart}
              notify={notify}
              money={money}
              formatNumber={formatNumber}
              onOpenWeek={openWeeklyWithFilters}
              onOpenDao={openDaoAnalysis}
              onNavigateImport={onNavigateImport}
              canImport={user?.role === "super_admin"}
              portfolioManager={user?.role === "portfolio_manager"}
              onCurrentMcrStatus={setCurrentMcrStatus}
              compactOverview
            />
          </Suspense>
        )}

        {tab === "week" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.week} />}>
            {selected?.contract_no && (
              <CreditDetail
                row={selected}
                user={user}
                api={api}
                money={money}
                onClose={closeSelected}
                onAction={() => { refresh(); setReloadKey((value) => value + 1); closeSelected(); }}
                notify={notify}
                prevRow={selectedContext?.index > 0 ? selectedContext.rows[selectedContext.index - 1] : null}
                nextRow={selectedContext?.rows && selectedContext.index < selectedContext.rows.length - 1 ? selectedContext.rows[selectedContext.index + 1] : null}
                onNavigate={navigateSelected}
              />
            )}
            <MonthlyPlanning
              key={`month-${reloadKey}`}
              api={api}
              month={month}
              user={user}
              money={money}
              initialFilters={weeklyInitialFilters}
              onOpen={openRow}
              notify={notify}
            />
          </Suspense>
        )}

        {tab === "calendar" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.calendar} />}>
            {selected?.contract_no && (
              <ActionForm
                api={api}
                user={user}
                item={selected}
                onSaved={() => { refresh(); setReloadKey((value) => value + 1); closeSelected(); }}
                notify={notify}
              />
            )}
            <Calendar key={`calendar-${reloadKey}`} api={api} user={user} month={month} onOpen={openRow} onOpenVisitPlanner={() => setTab("prospection")} notify={notify} money={money} />
          </Suspense>
        )}

        {tab === "actions" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.actions} />}>
            <ActionForm api={api} user={user} item={selected} onSaved={refresh} notify={notify} />
            <ActionsJournal api={api} user={user} weekId={weeks.find((week) => week.week_start === weekStart)?.id} refreshKey={journalVersion} notify={notify} />
          </Suspense>
        )}

        {tab === "mission-orders" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL["mission-orders"]} />}>
            <MissionOrders api={api} user={user} notify={notify} />
          </Suspense>
        )}

        {tab === "prospection" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.prospection} />}>
            <ProspectionTrips
              api={api}
              user={user}
              notify={notify}
              onOpenMissionOrder={() => setTab("mission-orders")}
            />
          </Suspense>
        )}

        {tab === "history" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.history} />}>
            <CreditHistory api={api} initialContract={selected?.contract_no} money={money} notify={notify} />
          </Suspense>
        )}

        {tab === "dao" && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.dao} />}>
            <DaoAnalysis
              api={api}
              selectedDao={selectedDao || selected?.agent_name}
              weekStart={weekStart}
              money={money}
              formatNumber={formatNumber}
              notify={notify}
            />
          </Suspense>
        )}

        {tab === "rules" && canAccessRules && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.rules} />}>
            <RulesPage api={api} user={user} onGenerated={refresh} notify={notify} />
          </Suspense>
        )}

        {tab === "alert-settings" && canAccessRules && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL["alert-settings"]} />}>
            <AlertSettings api={api} notify={notify} />
          </Suspense>
        )}

        {tab === "tests" && canAccessRules && (
          <Suspense fallback={<TabFallback label={TAB_SUSPENSE_LABEL.tests} />}>
            <RuleTests api={api} />
          </Suspense>
        )}

      </div>

      <ToastHost toasts={toasts} onDismiss={dismissToast} />
    </div>
    </PlanningDensityContext.Provider>
  );
}
