export default function PriorityBadge({ value }) {
  return <span className={`planning-priority planning-${String(value || "p5").toLowerCase()}`}>{value || "P5"}</span>;
}
