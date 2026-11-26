export default function TopProgress({ active, label = "Chargement en cours" }) {
  if (!active) return null;

  return (
    <div
      className="planning-top-progress"
      role="progressbar"
      aria-busy="true"
      aria-label={label}
    >
    </div>
  );
}
