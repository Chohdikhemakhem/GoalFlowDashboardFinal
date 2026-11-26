import fs from "node:fs/promises";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const outputDir = "outputs/qa_remediation_20261117";
await fs.mkdir(outputDir, { recursive: true });

const wb = Workbook.create();
const navy = "#0B1B2B";
const blue = "#1E5BB8";
const green = "#DCFCE7";
const amber = "#FEF3C7";
const muted = "#F1F5F9";

function formatTitle(sheet, title, subtitle, columns) {
  sheet.showGridLines = false;
  sheet.mergeCells(`A1:${columns}1`);
  sheet.getRange("A1").values = [[title]];
  sheet.getRange("A1").format = {
    fill: navy,
    font: { name: "Arial", size: 15, bold: true, color: "#FFFFFF" },
    horizontalAlignment: "left",
    verticalAlignment: "center",
  };
  sheet.getRange("A1").format.rowHeight = 26;
  sheet.mergeCells(`A2:${columns}2`);
  sheet.getRange("A2").values = [[subtitle]];
  sheet.getRange("A2").format = {
    font: { name: "Arial", size: 10, italic: true, color: "#475569" },
    verticalAlignment: "center",
  };
}

function styleHeader(range) {
  range.format = {
    fill: blue,
    font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" },
    horizontalAlignment: "center",
    verticalAlignment: "center",
    wrapText: true,
    borders: { preset: "all", style: "thin", color: "#D6E0EE" },
  };
  range.format.rowHeight = 30;
}

function styleBody(range) {
  range.format = {
    font: { name: "Arial", size: 10, color: "#172033" },
    verticalAlignment: "top",
    wrapText: true,
    borders: { preset: "all", style: "thin", color: "#D6E0EE" },
  };
}

function setWidths(sheet, widths) {
  for (const [column, width] of widths) sheet.getRange(`${column}:${column}`).format.columnWidth = width;
}

const summary = wb.worksheets.add("Synthese");
formatTitle(summary, "Rapport QA - Remediation QA2-001 a QA2-007", "MicroCred Goal Flow | 17 novembre 2026 | environnement QA isole microcred_qa", "H");
summary.getRange("A4:B8").values = [
  ["Environnement", "microcred_qa | microcred_qa_pgdata | microcred_qa_internal"],
  ["Donnees", "Jeux synthetiques QA uniquement. Aucune base habituelle, donnee reelle ou historique MCR n'a ete modifie."],
  ["Conclusion", "Corrections QA2-001 a QA2-007 appliquees et validees par les controles indiques ci-dessous."],
  ["Backend", "55 tests de controles de securite reussis dans le conteneur QA (231,43 s)."],
  ["Frontend", "Build Vite reussi. Verifications navigateur a 390, 430, 768, 1024, 1366 et 1920 px."],
];
summary.getRange("A4:A8").format = { fill: muted, font: { name: "Arial", size: 10, bold: true, color: navy }, verticalAlignment: "top" };
styleBody(summary.getRange("A4:B8"));
for (let row = 4; row <= 8; row += 1) summary.getRange(`B${row}:H${row}`).merge();
summary.getRange("A10:H10").merge();
summary.getRange("A10").values = [["Statut des anomalies"]];
summary.getRange("A10").format = { fill: navy, font: { name: "Arial", size: 11, bold: true, color: "#FFFFFF" } };
summary.getRange("A11:H11").values = [["ID", "Statut", "Decision metier appliquee", "Cause technique", "Correction", "Preuve", "Avant / apres", "Limite"]];
styleHeader(summary.getRange("A11:H11"));
const anomalyRows = [
  ["QA2-001", "CORRIGE ET VALIDE", "TAEG est lisible par tout profil authentifie, avec perimetre serveur.", "Les filtres TAEG ne contraignaient que la region et le test SUPPORT attendait encore 403.", "Roles de lecture unifies et filtres region/agence/GP appliques dans TAEG et son historique.", "55 tests backend, test des roles TAEG.", "403/portee incomplete -> 200 filtre.", "Le perimetre SUPPORT reste celui deja defini par data_scope."],
  ["QA2-002", "CORRIGE ET VALIDE", "Fiche agent et compte utilisateur sont independants.", "Creation automatique pouvait provisionner une identite ambigue sur plusieurs fiches.", "Le provisionnement automatique ignore les identites ambigues; le seed ne cree plus de comptes GP implicites.", "Tests agents sans login, doublons et multi-agence.", "Comptes automatiques possibles -> aucune creation sur ambiguite.", "Les doublons historiques restent a valider manuellement."],
  ["QA2-003", "CORRIGE ET VALIDE", "Un CURRENT_STATE de meme date remplace le jeu actif correspondant.", "Le lot precedent etait archive en snapshot au lieu d'etre remplace.", "Suppression du seul payload courant correspondant, dans la transaction apres validation complete du fichier.", "Test import premier fichier, invalide, remplacement et reimport.", "Ancienne ligne coexistante -> nouveau jeu seul.", "Les snapshots historiques independants ne sont pas touches."],
  ["QA2-004", "CORRIGE ET VALIDE", "Suppression de compte sans suppression de fiche agent.", "Endpoint users refusait specialement la suppression de compte GP lie a un agent.", "Suppression du compte uniquement; fiche, metriques et objectifs conserves. Sans compte: desactivation explicite de l'agent.", "Tests suppression, conservation historique, desactivation et repetition.", "409 bloque -> contrat API coherent.", "Suppression utilisateur reste soumise aux permissions existantes."],
  ["QA2-005", "CORRIGE ET VALIDE", "Fixture uniquement.", "principal_outstanding et d'autres valeurs de scenario etaient fournis deux fois a LoanRaw.", "Doublons retires de la fixture, sans toucher au modele SQLAlchemy.", "Test cohortes metriques reussi.", "TypeError fixture -> test atteint les metriques.", "Aucun comportement applicatif modifie."],
  ["QA2-006", "NON APPLICABLE APRES CLARIFICATION METIER", "Pending GP est une attention de compte existant, pas un nouveau GP sans compte.", "Le test cherchait cette cle dans la mauvaise categorie de la reponse.", "Attente test alignee sur existing_accounts_requiring_attention.", "Test audit GP dans 55 tests backend.", "KeyError -> categorie contractuelle correcte.", "Aucune cle artificielle ajoutee a l'API."],
  ["QA2-007", "CORRIGE ET VALIDE", "Les graphiques et controles doivent rester dans le flux mobile.", "Legend Recharts et en-tetes flex wraps formaient des colonnes hors carte.", "Legendes HTML dans le flux; panneaux et en-tetes flex empiles a <=767 px; outils tableau adaptes.", "6 captures et mesures scrollWidth sur navigateur Edge/Playwright.", "Legendes chevauchantes -> cartes empilees lisibles.", "Les tableaux larges gardent un scroll interne intentionnel."],
];
summary.getRange("A12:H18").values = anomalyRows;
styleBody(summary.getRange("A12:H18"));
summary.getRange("B12:B18").format = { fill: green, font: { name: "Arial", size: 10, bold: true, color: "#166534" }, verticalAlignment: "top", wrapText: true, borders: { preset: "all", style: "thin", color: "#D6E0EE" } };
summary.getRange("B17").format = { fill: amber, font: { name: "Arial", size: 10, bold: true, color: "#92400E" }, verticalAlignment: "top", wrapText: true, borders: { preset: "all", style: "thin", color: "#D6E0EE" } };
summary.getRange("A12:H18").format.rowHeight = 65;
setWidths(summary, [["A", 14], ["B", 22], ["C", 32], ["D", 34], ["E", 38], ["F", 28], ["G", 26], ["H", 28]]);
summary.freezePanes.freezeRows(11);

const tests = wb.worksheets.add("Tests et captures");
formatTitle(tests, "Tests executes et preuves", "Executions limitees a l'environnement QA", "G");
tests.getRange("A4:G4").values = [["Domaine", "Commande ou scenario", "Resultat", "Statut", "Preuve", "Perimetre", "Observation"]];
styleHeader(tests.getRange("A4:G4"));
tests.getRange("A5:G11").values = [
  ["Backend", "pytest tests/test_security_controls.py", "55 passed, 82 warnings, 231,43 s", "PASS", "security-controls-final.log", "Conteneur qa-backend, base temporaire de test", "Warnings historiques/deprecation documentes; aucun echec."],
  ["Import CURRENT_STATE", "Premier import, fichier invalide, remplacement meme date, reimport", "Lot actif et ligne correspondants au second fichier uniquement", "PASS", "test_current_state_import...", "SQLite temporaire dans qa-backend", "Le fichier invalide conserve le jeu precedent."],
  ["Comptes GP", "Suppression login avec agent; desactivation agent sans login", "Fiche, metrique et objectif conserves; repetition coherente", "PASS", "tests security_controls", "SQLite temporaire dans qa-backend", "Aucune suppression de fiche agent."],
  ["Metriques", "Cohortes qualite", "Fixture corrigee, test atteint le calcul", "PASS", "test_metrics_chart...", "SQLite temporaire dans qa-backend", "Modele LoanRaw inchange."],
  ["Frontend", "npm --prefix frontend run build", "Succes Vite", "PASS", "sortie build", "Code frontend", "Avertissement de taille de bundle seulement."],
  ["Responsive", "Edge/Playwright aux six dimensions demandees", "scrollWidth = innerWidth dans les six vues; panneaux graphiques non chevauchants", "PASS", "outputs/qa_remediation_20261117/playwright", "QA frontend", "Captures avant disponibles dans outputs/qa_campaign_20261116/playwright."],
  ["Controle final", "git diff --check", "Succes", "PASS", "sortie commande", "Arbre de travail existant", "Avertissements CRLF sans erreur de whitespace."],
];
styleBody(tests.getRange("A5:G11"));
tests.getRange("D5:D11").format = { fill: green, font: { name: "Arial", size: 10, bold: true, color: "#166534" }, verticalAlignment: "top", wrapText: true, borders: { preset: "all", style: "thin", color: "#D6E0EE" } };
tests.getRange("A5:G11").format.rowHeight = 44;
setWidths(tests, [["A", 20], ["B", 46], ["C", 37], ["D", 13], ["E", 32], ["F", 34], ["G", 42]]);
tests.freezePanes.freezeRows(4);

const responsive = wb.worksheets.add("Responsive");
formatTitle(responsive, "Verification responsive apres correction", "Mesures obtenues dans Edge automatise sur le Dashboard QA", "F");
responsive.getRange("A4:F4").values = [["Vue", "Viewport", "scrollWidth", "Largeur panneau 1", "Largeur panneau 2", "Resultat"]];
styleHeader(responsive.getRange("A4:F4"));
responsive.getRange("A5:F10").values = [
  ["mobile-390", "390 x 844", 390, 366, 366, "PASS"],
  ["mobile-430", "430 x 932", 430, 406, 406, "PASS"],
  ["tablet-768", "768 x 1024", 768, 659, 659, "PASS"],
  ["tablet-1024", "1024 x 768", 1024, 904, 904, "PASS"],
  ["desktop-1366", "1366 x 768", 1366, 1095, 1095, "PASS"],
  ["desktop-1920", "1920 x 1080", 1920, 1580, 1580, "PASS"],
];
styleBody(responsive.getRange("A5:F10"));
responsive.getRange("F5:F10").format = { fill: green, font: { name: "Arial", size: 10, bold: true, color: "#166534" }, horizontalAlignment: "center", verticalAlignment: "center", borders: { preset: "all", style: "thin", color: "#D6E0EE" } };
responsive.getRange("A13:F13").merge();
responsive.getRange("A13").values = [["Controle visuel: a 390 px, les selecteurs passent sous le titre, les deux graphes et leurs legendes sont contenus dans leurs cartes et la table large conserve son defilement interne."]];
responsive.getRange("A13").format = { fill: muted, font: { name: "Arial", size: 10, italic: true, color: "#475569" }, wrapText: true, verticalAlignment: "center" };
responsive.getRange("A13:F13").format.rowHeight = 34;
setWidths(responsive, [["A", 20], ["B", 18], ["C", 16], ["D", 20], ["E", 20], ["F", 14]]);
responsive.freezePanes.freezeRows(4);

wb.recalculate();
console.log((await wb.inspect({ kind: "table", range: "Synthese!A10:H18", include: "values,formulas", tableMaxRows: 12, tableMaxCols: 8 })).ndjson);
console.log((await wb.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!", options: { useRegex: true, maxResults: 50 } })).ndjson);
const preview = await wb.render({ sheetName: "Synthese", range: "A1:H18", scale: 1.1, format: "png" });
await fs.writeFile(`${outputDir}/qa_remediation_preview.png`, new Uint8Array(await preview.arrayBuffer()));
const output = await SpreadsheetFile.exportXlsx(wb);
await output.save(`${outputDir}/MicroCred_QA_Remediation_2026-11-17.xlsx`);
