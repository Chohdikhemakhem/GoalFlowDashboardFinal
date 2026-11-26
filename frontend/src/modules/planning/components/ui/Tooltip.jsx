export default function Tooltip({ text, children, id }) {
  if (!text) return children;
  const tooltipId = id || `planning-tooltip-${String(text).length}-${String(text).replaceAll(/\W/g, "").slice(0, 24)}`;
  return (
    <span className="planning-tooltip" tabIndex={0} aria-describedby={tooltipId}>
      {children}
      <span className="planning-tooltip-bubble" role="tooltip" id={tooltipId}>
        {text}
      </span>
    </span>
  );
}
