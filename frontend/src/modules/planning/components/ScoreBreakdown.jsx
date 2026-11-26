import { normalizeScoreBreakdown, scoreBreakdownMaxContribution } from "./scoreBreakdownData";

export default function ScoreBreakdown({ breakdown, riskScore, finalScore }) {
  const entries = normalizeScoreBreakdown(breakdown);
  const complete = entries.filter((item) => !item.missing).length;
  const maxContribution = scoreBreakdownMaxContribution(entries);
  return (
    <div className="planning-table-wrap table-scroll">
      <table className="planning-table">
        <thead>
          <tr>
            <th>Composante</th>
            <th>Valeur</th>
            <th>Normalisé</th>
            <th>Poids</th>
            <th>Contribution</th>
            <th>Qualité</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td colSpan="6">Complétude des données : {complete} / {entries.length} composantes disponibles</td>
          </tr>
          {entries.length === 0 && (
            <tr><td colSpan="6">Aucune décomposition détaillée n’est disponible pour ce dossier.</td></tr>
          )}
          {entries.map((value) => {
            const contribution = Number.isFinite(value.contribution) ? value.contribution : null;
            const ratio = contribution === null ? 0 : Math.abs(contribution) / maxContribution;
            return (
              <tr key={value.key}>
                <td>{value.key.replaceAll("_", " ")}</td>
                <td>{value.raw ?? "—"}</td>
                <td>{value.normalized}</td>
                <td>{Number.isFinite(value.weight) ? `${Math.round(value.weight * 100)} %` : "—"}</td>
                <td>
                  <div style={{ display: "grid", gap: 4, minWidth: 120 }}>
                    <span className="planning-numeric">{contribution ?? "—"}</span>
                    <span className="planning-contrib-bar" aria-hidden="true">
                      <span style={{ width: `${Math.round(ratio * 100)}%` }} />
                    </span>
                  </div>
                </td>
                <td>{value.missing ? "Donnée manquante (valeur neutre)" : "Disponible"}</td>
              </tr>
            );
          })}
          <tr className="planning-total-row">
            <td colSpan="4">Score risque / final</td>
            <td colSpan="2">{riskScore} / {finalScore}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
