import fs from "node:fs/promises";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const outputDir = "outputs/qa_campaign_phase2_20261116";
await fs.mkdir(outputDir, { recursive: true });
const api = JSON.parse(await fs.readFile("qa_api_inventory.json", "utf8"));
const wb = Workbook.create();
const navy = "#0B1B2B", blue = "#1E5BB8", pale = "#EAF2F8", amber = "#FFF4CC", red = "#FDE8E7", green = "#DCFCE7";

function setup(sheet, title, columns) {
  sheet.showGridLines = false;
  sheet.getRange(`A1:${columns}1`).merge(); sheet.getRange("A1").values = [[title]];
  sheet.getRange("A1").format = { fill: navy, font: { name: "Arial", size: 16, bold: true, color: "#FFFFFF" }, rowHeight: 28 };
  sheet.getRange(`A2:${columns}2`).merge(); sheet.getRange("A2").values = [["MicroCred Goal Flow - Phase 2 QA - environnement isolé microcred_qa - 16 novembre 2026"]];
  sheet.getRange("A2").format = { font: { name: "Arial", size: 10, italic: true, color: "#475569" } };
}
function header(range) { range.format = { fill: navy, font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true, rowHeight: 30 }; }
function style(range) { range.format = { font: { name: "Arial", size: 10, color: "#1F2937" }, verticalAlignment: "center", wrapText: true, borders: { preset: "all", style: "thin", color: "#D8E0E8" } }; }
function widths(sheet, values) { for (const [col, width] of values) sheet.getRange(`${col}:${col}`).format.columnWidth = width; }

const summary = wb.worksheets.add("Synthèse"); setup(summary, "Rapport QA - Phase 2", "G");
summary.getRange("A4:B11").values = [
  ["Décision", "VALIDATION PARTIELLE - anomalies bloquantes ouvertes"],
  ["Isolation", "QA uniquement : microcred_qa / microcred_qa_pgdata / microcred_qa_internal / 18000-15173-5432"],
  ["Navigateur réel", "PASS : Edge + Playwright, 8 rôles et 6 résolutions, 9/9 scénarios"],
  ["API OpenAPI", "176 opérations inventoriées ; 87 GET sans paramètre exécutés ; 89 non exécutées (écriture ou paramètres)"],
  ["Sécurité", "PARTIAL : 46 passés / 7 échecs / 74 avertissements, suite réellement exécutée"],
  ["Frontend", "PASS : build Vite et 5 tests ScoreBreakdown"],
  ["Anomalie visuelle", "FAIL : le rendu mobile 390 px montre des débordements/coupures de panneaux et légendes graphiques"],
  ["Périmètre restant", "Imports complets, exports contrôlés, mutations QA, endpoints paramétrés/écriture : non exécutés"],
];
summary.getRange("A4:A11").format = { fill: pale, font: { name: "Arial", size: 10, bold: true, color: navy } };
summary.getRange("B4").format = { fill: amber, font: { name: "Arial", size: 10, bold: true, color: "#8A4B00" } };
style(summary.getRange("A4:B11"));
for (let row = 4; row <= 11; row += 1) summary.getRange(`B${row}:G${row}`).merge();
summary.getRange("A4:G11").format.rowHeight = 34;
summary.getRange("A14:G14").merge(); summary.getRange("A14").values = [["Anomalies confirmées - aucune correction métier appliquée pendant cette phase"]]; summary.getRange("A14").format = { fill: navy, font: { name: "Arial", size: 11, bold: true, color: "#FFFFFF" } };
summary.getRange("A15:G22").values = [
  ["ID", "Statut", "Preuve", "Constat", "Impact", "Action recommandée", "Portée"],
  ["QA2-001", "FAIL", "test_security_controls.py", "TAEG /periods renvoie 200 à AGENCY_MANAGER ; le test attend 403.", "Contrôle d'accès TAEG à confirmer/corriger.", "Analyse permission API dédiée.", "Backend"],
  ["QA2-002", "FAIL", "test_security_controls.py", "Création automatique GP laisse/détecte deux comptes au lieu d'un dans 2 scénarios.", "Doublons de compte GP.", "Analyse lifecycle/rapprochement.", "Backend"],
  ["QA2-003", "FAIL", "test_security_controls.py", "Réimport CURRENT_STATE test : résultat réel 0 au lieu de 1.", "Idempotence import à vérifier.", "Reproduire avec fixture isolée.", "Backend"],
  ["QA2-004", "FAIL", "test_security_controls.py", "Suppression GP renvoie 409 lifecycle plutôt que 200 attendu.", "Contrat test/API divergent.", "Décider contrat métier, mettre test ou API en cohérence.", "Backend"],
  ["QA2-005", "FAIL", "test_security_controls.py", "Fixture métriques construit LoanRaw avec principal_outstanding doublonné.", "Test non exécutable pour ce scénario.", "Corriger fixture de test uniquement.", "Tests"],
  ["QA2-006", "FAIL", "test_security_controls.py", "Audit GP : identité Pending GP absente (KeyError).", "Diagnostic de comptes incomplet selon test.", "Revoir réponse ou fixture.", "Backend/tests"],
  ["QA2-007", "FAIL", "capture mobile-390.png", "Panneaux latéraux et légendes de graphiques coupés/chevauchés à 390 px.", "Responsive mobile dégradé.", "Corriger dans une mission UI séparée.", "Frontend"],
];
header(summary.getRange("A15:G15")); style(summary.getRange("A16:G22")); summary.getRange("B16:B22").format = { fill: red, font: { name: "Arial", size: 10, bold: true, color: "#991B1B" } };
widths(summary, [["A",16],["B",14],["C",30],["D",45],["E",30],["F",40],["G",18]]);

const tests = wb.worksheets.add("Tests exécutés"); setup(tests, "Cas exécutés et résultats", "H");
tests.getRange("A4:H4").values = [["ID", "Domaine", "Scénario", "Résultat", "Statut", "Preuve", "Durée", "Remarque"]]; header(tests.getRange("A4:H4"));
const testRows = [
  ["QA2-UI-001", "Navigation", "8 profils : connexion, menus visibles, clic sur chaque entrée", "9/9 Playwright", "PASS", "results.json + 8 captures", "60 s", "Console sans pageerror dans le scénario"],
  ["QA2-UI-002", "Responsive", "390, 430, 768, 1024, 1366, 1920", "6 résolutions parcourues", "PARTIAL", "6 captures", "7.6 s", "Assertion scrollWidth verte ; défaut visuel relevé à 390 px"],
  ["QA2-API-001", "API", "GET OpenAPI sans chemin/query requis ; anonyme + SUPER_ADMIN", "87/87 exécutés", "PASS", "qa_api_inventory.json", "~4 s", "86 retours authentifiés 200, 1 retour 404 ; 86 anonymes 401, health 200"],
  ["QA2-BE-001", "Sécurité", "tests/test_security_controls.py", "46 passés / 7 échoués", "PARTIAL", "qa-security-controls.log", "306.89 s", "Collecte SQLite réparée ; anomalies détaillées en Synthèse"],
  ["QA1-BE-001", "MCR_SAVING", "tests/test_savings_accounts.py", "12 passés", "PASS", "Rapport Phase 1", "16.24 s", "Résultat de campagne précédente conservé"],
  ["QA2-FE-001", "Frontend", "npm run build", "Succès", "PASS", "sortie CI", "3.47 s", "Avertissement bundle >500 kB"],
  ["QA2-FE-002", "Frontend", "test:score-breakdown", "5 passés", "PASS", "sortie CI", "210 ms", "Null/incomplet couvert"],
  ["QA2-IMP-001", "Imports", "MCR, MCR_SAVING, SCHEDULE XLSX/CSV + rollback", "Non exécuté", "NOT RUN", "-", "-", "Fichiers/scénarios de mutation QA non lancés"],
  ["QA2-EXP-001", "Exports", "Excel/PDF/Word : contenu/totaux/droits", "Non exécuté", "NOT RUN", "-", "-", "À exécuter avec jeux QA enrichis"],
  ["QA2-CRUD-001", "Métier", "Utilisateurs, objectifs, Planning, TAEG/TEG", "Non exécuté", "NOT RUN", "-", "-", "Écritures QA hors périmètre réalisé"],
];
tests.getRange(`A5:H${4 + testRows.length}`).values = testRows; style(tests.getRange(`A5:H${4 + testRows.length}`)); tests.freezePanes.freezeRows(4); widths(tests, [["A",16],["B",18],["C",42],["D",23],["E",14],["F",28],["G",15],["H",45]]);

const endpoints = wb.worksheets.add("API - 176 opérations"); setup(endpoints, "Matrice OpenAPI - API QA", "K");
endpoints.getRange("A4:K4").values = [["Méthode","URL","Opération","Résumé","Auth OpenAPI","Paramètre chemin","Query requise","HTTP anonyme","HTTP SUPER_ADMIN","Statut","Motif"]]; header(endpoints.getRange("A4:K4"));
const apiRows = api.inventory.map((row) => [row.method,row.path,row.operation_id || "",row.summary || "",String(row.auth_declared),String(row.has_path_parameter),String(row.has_required_query),row.unauthenticated_http ?? "",row.super_admin_http ?? "",row.status,row.reason]);
endpoints.getRange(`A5:K${4 + apiRows.length}`).values = apiRows; style(endpoints.getRange(`A5:K${4 + apiRows.length}`)); endpoints.freezePanes.freezeRows(4); widths(endpoints, [["A",12],["B",48],["C",42],["D",28],["E",14],["F",14],["G",14],["H",16],["I",19],["J",14],["K",52]]);

const permissions = wb.worksheets.add("Profils UI"); setup(permissions, "Parcours navigateur par profil", "F");
permissions.getRange("A4:F4").values = [["Profil", "Connexion", "Menus parcourus", "Erreurs console", "Capture", "Statut"]]; header(permissions.getRange("A4:F4"));
const roles = ["SUPER_ADMIN","ADMIN","SUPPORT","COMMITTEE_MEMBER","PORTFOLIO_MANAGER","AGENCY_MANAGER","REGIONAL_MANAGER_NORD","REGIONAL_MANAGER_SUD"];
permissions.getRange("A5:F12").values = roles.map((role) => [role,"OK","Toutes les entrées visibles cliquées","Aucune pageerror observée",`${role.toLowerCase()}-navigation.png`,"PASS"]); style(permissions.getRange("A5:F12")); permissions.getRange("F5:F12").format = { fill: green, font: { name: "Arial", size: 10, bold: true, color: "#166534" } }; widths(permissions, [["A",30],["B",18],["C",42],["D",30],["E",38],["F",14]]);

wb.recalculate();
console.log((await wb.inspect({ kind: "table", range: "Synthèse!A4:G22", include: "values,formulas", tableMaxRows: 25, tableMaxCols: 7 })).ndjson);
console.log((await wb.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!", options: { useRegex: true, maxResults: 100 } })).ndjson);
for (const [sheetName, range, file] of [["Synthèse","A1:G22","phase2_summary_preview.png"],["Tests exécutés","A1:H14","phase2_tests_preview.png"],["API - 176 opérations","A1:K24","phase2_api_preview.png"],["Profils UI","A1:F12","phase2_profiles_preview.png"]]) {
  const preview = await wb.render({ sheetName, range, scale: 1.2, format: "png" });
  await fs.writeFile(`${outputDir}/${file}`, new Uint8Array(await preview.arrayBuffer()));
}
const output = await SpreadsheetFile.exportXlsx(wb); await output.save(`${outputDir}/MicroCred_QA_Phase2_2026-11-16.xlsx`);
