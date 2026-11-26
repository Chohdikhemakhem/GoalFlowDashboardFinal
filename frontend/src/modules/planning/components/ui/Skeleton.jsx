export default function Skeleton({ className = "", style, ...rest }) {
  return <div className={`planning-skeleton ${className}`} style={style} aria-hidden="true" {...rest} />;
}

export function SkeletonKpi() {
  return <Skeleton className="planning-skeleton planning-skeleton-kpi" />;
}

export function SkeletonChart() {
  return <Skeleton className="planning-skeleton planning-skeleton-chart" />;
}

export function SkeletonPanel({ height = 220 }) {
  return <Skeleton className="planning-skeleton planning-skeleton-panel" style={{ height }} />;
}

export function SkeletonTable({ rows = 8, columns = 6 }) {
  return (
    <div className="planning-panel" aria-hidden="true">
      <Skeleton className="planning-skeleton planning-skeleton-block" style={{ width: "34%", height: 14, marginBottom: 14 }} />
      <Skeleton className="planning-skeleton planning-skeleton-row" style={{ height: 37 }} />
      {Array.from({ length: rows - 1 }, (_, index) => (
        <Skeleton key={index} className="planning-skeleton planning-skeleton-row" />
      ))}
    </div>
  );
}

export function SkeletonKpiGrid({ count = 5 }) {
  return (
    <div className="planning-kpi-grid" aria-hidden="true">
      {Array.from({ length: count }, (_, index) => <SkeletonKpi key={index} />)}
    </div>
  );
}
