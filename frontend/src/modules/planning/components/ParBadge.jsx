const LABELS = { PREVENTIF: "Préventif", EARLY_WARNING: "Alerte précoce", EARLY_PAR: "Early PAR", PAR30: "PAR30", PAR60: "PAR60", PAR90: "PAR90", PAR120: "PAR120", PAR180: "PAR180", "PAR365+": "PAR365+" };
const TONES = { PREVENTIF: "p5", EARLY_WARNING: "p4", EARLY_PAR: "p3", PAR30: "p2", PAR60: "p2", PAR90: "p1", PAR120: "p1", PAR180: "p1", "PAR365+": "p1" };

export default function ParBadge({ value }) {
  if (!value) return <span className="planning-priority planning-p4">—</span>;
  return <span className={`planning-priority planning-${TONES[value] || "p4"}`}>{LABELS[value] || value}</span>;
}
