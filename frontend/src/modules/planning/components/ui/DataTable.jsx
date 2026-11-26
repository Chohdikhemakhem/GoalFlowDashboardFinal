import { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { ArrowDown, ArrowUp, ArrowUpDown, Check, Columns3, Copy, Info, ListFilter, Rows3 } from "lucide-react";
import Skeleton from "./Skeleton";
import ErrorState from "./ErrorState";
import EmptyState from "./EmptyState";
import Spinner from "./Spinner";
import PlanningDensityContext from "./PlanningDensityContext";

const DEFAULT_PAGE_SIZES = [50, 100, 200, 500];

function readVisibleColumns(storageKey, columns) {
  if (!storageKey) return null;
  try {
    const raw = window.sessionStorage.getItem(`planning:columns:${storageKey}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed) || !parsed.length) return null;
    const valid = new Set(columns.map((column) => column.key));
    const kept = parsed.filter((key) => valid.has(key));
    const alwaysVisible = columns.filter((column) => column.alwaysVisible).map((column) => column.key);
    return kept.length || alwaysVisible.length
      ? [...new Set([...kept, ...alwaysVisible])]
      : null;
  } catch {
    return null;
  }
}

export function copyText(value) {
  const text = String(value ?? "");
  if (!text) return Promise.resolve(false);
  if (navigator.clipboard?.writeText) {
    return navigator.clipboard.writeText(text).then(() => true, () => fallbackCopy(text));
  }
  return Promise.resolve(fallbackCopy(text));
}

function fallbackCopy(text) {
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand("copy");
    document.body.removeChild(textarea);
    return true;
  } catch {
    return false;
  }
}

function Copyable({ value, render }) {
  const [copied, setCopied] = useState(false);
  const display = render ? render(value) : (value ?? "—");
  if (value == null || value === "") return <>{display}</>;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
      {display}
      <button
        type="button"
        className="planning-copy-button"
        onClick={(event) => {
          event.stopPropagation();
          copyText(value).then(() => {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
          });
        }}
        aria-label={`Copier ${value}`}
        title="Copier"
      >
        {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
      </button>
    </span>
  );
}

export default function DataTable({
  columns,
  rows = [],
  rowKey = "id",
  loading = false,
  refreshing = false,
  error = null,
  emptyTitle = "Aucun dossier",
  emptyMessage,
  emptyActionLabel,
  onEmptyAction,
  pagination = null,
  sort = null,
  storageKey = null,
  ariaLabel = "Tableau",
  onRowClick = null,
  selectedKey = null,
  renderRowActions = null,
  footerExtra = null,
  skeletonRows = 8,
  stickyColumns = null,
  height = null,
  density: controlledDensity = null,
  onDensityChange = null,
}) {
  const scrollRef = useRef(null);
  const densityContext = useContext(PlanningDensityContext);
  const [edgeState, setEdgeState] = useState({ bottom: false, right: false });
  const [columnPickerOpen, setColumnPickerOpen] = useState(false);
  const [internalDensity, setInternalDensity] = useState(() => {
    if (controlledDensity) return controlledDensity;
    try {
      return window.sessionStorage.getItem("planning:density") === "compact" ? "compact" : "comfortable";
    } catch {
      return "comfortable";
    }
  });
  const density = controlledDensity || densityContext?.density || internalDensity;
  const setDensity = useCallback((next) => {
    if (densityContext) densityContext.setDensity(next);
    else if (!controlledDensity) setInternalDensity(next);
    onDensityChange?.(next);
    if (!densityContext) {
      try {
        window.sessionStorage.setItem("planning:density", next);
      } catch { /* stockage indisponible : silencieux */ }
    }
  }, [controlledDensity, densityContext, onDensityChange]);

  const allColumns = useMemo(() => columns, [columns]);
  const [visibleKeys, setVisibleKeys] = useState(() => readVisibleColumns(storageKey, allColumns) || allColumns.map((column) => column.key));
  const visibleColumns = useMemo(() => {
    const order = new Map(visibleKeys.map((key, index) => [key, index]));
    return allColumns
      .filter((column) => visibleKeys.includes(column.key))
      .sort((left, right) => (order.get(left.key) ?? 0) - (order.get(right.key) ?? 0));
  }, [allColumns, visibleKeys]);

  useEffect(() => {
    if (!storageKey) return;
    try {
      window.sessionStorage.setItem(`planning:columns:${storageKey}`, JSON.stringify(visibleKeys));
    } catch { /* silencieux */ }
  }, [storageKey, visibleKeys]);

  const pinnedKeys = useMemo(() => {
    if (stickyColumns) return stickyColumns;
    return visibleColumns.filter((column) => column.pinned).map((column) => column.key);
  }, [stickyColumns, visibleColumns]);

  const pinnedOffsets = useMemo(() => {
    const offsets = {};
    let accumulator = 0;
    for (const key of pinnedKeys) {
      offsets[key] = accumulator;
      const column = allColumns.find((entry) => entry.key === key);
      accumulator += column?.width || column?.minWidth || 120;
    }
    return offsets;
  }, [pinnedKeys, allColumns]);

  const updateScrollEdges = useCallback(() => {
    const node = scrollRef.current;
    if (!node) return;
    setEdgeState({
      bottom: node.scrollTop + node.clientHeight < node.scrollHeight - 4,
      right: node.scrollLeft + node.clientWidth < node.scrollWidth - 4,
    });
  }, []);

  useEffect(() => {
    updateScrollEdges();
    const node = scrollRef.current;
    if (!node) return undefined;
    node.addEventListener("scroll", updateScrollEdges, { passive: true });
    window.addEventListener("resize", updateScrollEdges);
    return () => {
      node.removeEventListener("scroll", updateScrollEdges);
      window.removeEventListener("resize", updateScrollEdges);
    };
  }, [updateScrollEdges, rows, visibleColumns]);

  // Remise en haut lors d'un changement de page ou de filtre (clé de tri / page).
  const resetToken = `${pagination?.page ?? 0}-${sort?.key ?? ""}-${sort?.dir ?? ""}`;
  const previousResetToken = useRef(resetToken);
  useEffect(() => {
    if (previousResetToken.current !== resetToken) {
      previousResetToken.current = resetToken;
      if (scrollRef.current) scrollRef.current.scrollTop = 0;
    }
  }, [resetToken]);

  const rangeStart = pagination && pagination.total > 0 ? pagination.page * pagination.pageSize + 1 : 0;
  const rangeEnd = pagination ? Math.min(pagination.total, (pagination.page + 1) * pagination.pageSize) : rows.length;

  const toggleSort = (column) => {
    if (!sort?.onChange || column.sortable !== true) return;
    sort.onChange(column.key === sort.key && sort.dir === "asc" ? null : column.key);
  };

  const showColumnPicker = allColumns.length > 8;

  return (
    <div className="planning-data-table" data-density={density}>
      <div className="planning-table-region">
        <div
          ref={scrollRef}
          className="planning-table-scroll table-scroll"
          tabIndex={0}
          role="region"
          aria-label={`${ariaLabel} — zone défilante`}
          aria-busy={loading ? "true" : "false"}
          style={height ? { maxHeight: height } : undefined}
        >
          {loading ? (
            <table className="planning-table" aria-hidden="true">
              <thead>
                <tr>
                  {visibleColumns.map((column) => (
                    <th key={column.key} style={{ width: column.width, minWidth: column.minWidth }}>{column.label}</th>
                  ))}
                  {renderRowActions && <th className="planning-row-actions-heading">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: skeletonRows }, (_, index) => (
                  <tr key={index}>
                    {visibleColumns.map((column) => (
                      <td key={column.key} style={{ width: column.width, minWidth: column.minWidth }}>
                        <Skeleton className="planning-skeleton-block" style={{ width: column.align === "right" ? "70%" : "85%", height: 13 }} />
                      </td>
                    ))}
                    {renderRowActions && (
                      <td className="planning-row-actions-cell">
                        <Skeleton className="planning-skeleton-block" style={{ width: 120, height: 32 }} />
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="planning-table">
              <thead>
                <tr>
                      {visibleColumns.map((column) => {
                        const pinned = pinnedKeys.includes(column.key);
                        const isLastPinned = pinned && pinnedKeys[pinnedKeys.length - 1] === column.key;
                        const sortable = column.sortable === true;
                        const active = sortable && sort && sort.key === column.key;
                        const ariaSort = active ? (sort.dir === "asc" ? "ascending" : "descending") : undefined;
                        return (
                          <th
                            key={column.key}
                            scope="col"
                            aria-sort={ariaSort}
                            className={`${pinned ? "is-pinned" : ""}${isLastPinned ? " is-pinned-last" : ""}`}
                            style={{
                              width: column.width,
                              minWidth: column.minWidth,
                              ...(pinned ? { left: pinnedOffsets[column.key] } : {}),
                            }}
                          >
                            <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                              {column.label}
                              {sortable && (
                                <button
                                  type="button"
                                  className="planning-copy-button"
                                  style={{ padding: 0, minHeight: 0, color: active ? "var(--planning-accent)" : undefined }}
                                  onClick={() => toggleSort(column)}
                                  aria-label={`Trier par ${column.label}${active ? ` (actuel : ${sort.dir === "asc" ? "croissant" : "décroissant"})` : ""}`}
                                  title="Trier"
                                  aria-pressed={active}
                                >
                                  {active
                                    ? sort.dir === "asc" ? <ArrowUp size={12} aria-hidden="true" /> : <ArrowDown size={12} aria-hidden="true" />
                                    : <ArrowUpDown size={12} aria-hidden="true" />}
                                </button>
                              )}
                            </span>
                          </th>
                        );
                      })}
                      {renderRowActions && <th scope="col" className="planning-row-actions-heading">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const key = typeof rowKey === "function" ? rowKey(row) : row[rowKey];
                  const clickable = Boolean(onRowClick);
                  return (
                    <tr
                      key={key}
                      className={`${clickable ? "planning-click-row" : ""}${selectedKey != null && String(selectedKey) === String(key) ? " is-selected" : ""}`}
                      tabIndex={clickable ? 0 : undefined}
                      onClick={clickable ? () => onRowClick(row) : undefined}
                      onKeyDown={clickable ? (event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          onRowClick(row);
                        }
                      } : undefined}
                    >
                      {visibleColumns.map((column) => {
                        const pinned = pinnedKeys.includes(column.key);
                        const isLastPinned = pinned && pinnedKeys[pinnedKeys.length - 1] === column.key;
                        const raw = column.accessor ? column.accessor(row) : row[column.key];
                        const content = column.render
                          ? column.render(raw, row)
                          : column.copyable
                            ? <Copyable value={raw} />
                            : raw ?? "—";
                        return (
                          <td
                            key={column.key}
                            className={`${column.align === "right" ? "planning-numeric" : ""}${pinned ? " is-pinned" : ""}${isLastPinned ? " is-pinned-last" : ""}`}
                            style={{
                              width: column.width,
                              minWidth: column.minWidth,
                              ...(pinned ? { left: pinnedOffsets[column.key] } : {}),
                            }}
                          >
                            {column.tooltip && raw != null && raw !== ""
                              ? <span title={column.tooltip(raw, row)}>{content}</span>
                              : content}
                          </td>
                        );
                      })}
                      {renderRowActions && (
                        <td className="planning-row-actions-cell">
                          <span className="planning-row-actions">{renderRowActions(row)}</span>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>
        <div className={`planning-table-edge is-bottom${edgeState.bottom ? " is-visible" : ""}`} aria-hidden="true" />
        <div className={`planning-table-edge is-right${edgeState.right ? " is-visible" : ""}`} aria-hidden="true" />
      </div>

      {!loading && error && <ErrorState error={error} keepDataHint={Boolean(rows.length)} />}
      {!loading && !error && rows.length === 0 && (
        <EmptyState
          title={emptyTitle}
          message={emptyMessage}
          actionLabel={emptyActionLabel}
          onAction={onEmptyAction}
        />
      )}

      <div className="planning-table-footer">
        <div className="planning-footer-meta">
          {pagination && pagination.total > 0 && (
            <span aria-live="polite">
              {rangeStart}–{rangeEnd} sur {pagination.total.toLocaleString("fr-FR")}
            </span>
          )}
          {pagination && pagination.total === 0 && <span>0 résultat</span>}
          {refreshing && !loading && (
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <Spinner size={12} label="Rafraîchissement" /> Mise à jour…
            </span>
          )}
          {footerExtra}
        </div>
        <div className="planning-footer-controls">
          {pagination && (
            <>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <span className="planning-muted">Lignes</span>
                <select
                  value={pagination.pageSize}
                  onChange={(event) => pagination.onPageSize?.(Number(event.target.value))}
                  aria-label="Nombre de lignes par page"
                >
                  {(pagination.sizes || DEFAULT_PAGE_SIZES).map((size) => <option key={size} value={size}>{size}</option>)}
                </select>
              </label>
              <button
                type="button"
                className="planning-button secondary"
                disabled={pagination.page <= 0}
                onClick={() => pagination.onPage?.(pagination.page - 1)}
              >
                Précédent
              </button>
              <button
                type="button"
                className="planning-button secondary"
                disabled={(pagination.page + 1) * pagination.pageSize >= pagination.total}
                onClick={() => pagination.onPage?.(pagination.page + 1)}
              >
                Suivant
              </button>
            </>
          )}
          {showColumnPicker && (
            <div className="planning-column-picker">
              <button
                type="button"
                className="planning-button secondary"
                aria-expanded={columnPickerOpen}
                aria-haspopup="true"
                onClick={() => setColumnPickerOpen((value) => !value)}
              >
                <Columns3 size={14} aria-hidden="true" />
                Colonnes
              </button>
              {columnPickerOpen && (
                <div className="planning-column-picker-panel" role="group" aria-label="Colonnes visibles">
                  <label style={{ fontWeight: 600, marginBottom: 2 }}>
                    <ListFilter size={13} aria-hidden="true" /> Colonnes affichées
                  </label>
                  {allColumns.map((column) => (
                    <label key={column.key}>
                      <input
                        type="checkbox"
                        checked={visibleKeys.includes(column.key)}
                        disabled={pinnedKeys.includes(column.key) || column.alwaysVisible}
                        onChange={(event) => {
                          const checked = event.target.checked;
                          setVisibleKeys((current) => {
                            if (checked) return [...current, column.key];
                            if (current.length <= 1) return current;
                            return current.filter((key) => key !== column.key);
                          });
                        }}
                      />
                      {column.label}
                      {pinnedKeys.includes(column.key) && <span className="planning-muted">(figée)</span>}
                      {column.alwaysVisible && <span className="planning-muted">(toujours visible)</span>}
                    </label>
                  ))}
                </div>
              )}
            </div>
          )}
          <div className="planning-density-setting">
            <span className="planning-density-label">
              <Rows3 size={15} aria-hidden="true" />
              Densité des lignes
              <span className="planning-density-help" title="Compacte : plus de dossiers visibles à l’écran. Confortable : lignes plus aérées.">
                <Info size={13} aria-hidden="true" />
              </span>
            </span>
            <div className="planning-density-toggle" role="group" aria-label="Densité des lignes">
            <button
              type="button"
              aria-pressed={density === "comfortable"}
              aria-label="Densité confortable"
              title="Lignes plus aérées"
              onClick={() => setDensity("comfortable")}
            >
              Confortable
            </button>
            <button
              type="button"
              aria-pressed={density === "compact"}
              aria-label="Densité compacte"
              title="Plus de dossiers visibles à l’écran"
              onClick={() => setDensity("compact")}
            >
              Compacte
            </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
