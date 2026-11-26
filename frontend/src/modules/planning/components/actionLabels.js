const ACTION_LABELS = {
  CONTACTE: "Contacté",
  NON_CONTACTE: "Non contacté",
  PROMESSE_DE_PAIEMENT: "Promesse de paiement",
  PAIEMENT_EFFECTUE: "Paiement effectué",
  VISITE_EFFECTUEE: "Visite effectuée",
  CLIENT_INJOIGNABLE: "Client injoignable",
  DIFFICULTE_IDENTIFIEE: "Difficulté identifiée",
  ESCALADE: "Escalade",
  DEPLACEMENT: "Déplacement",
};

export function actionLabel(value) {
  return ACTION_LABELS[value] || String(value || "Action").replaceAll("_", " ");
}
