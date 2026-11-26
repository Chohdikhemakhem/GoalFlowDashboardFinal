import fs from "node:fs/promises";
import { Workbook, SpreadsheetFile } from "@oai/artifact-tool";

const outputDir = "outputs/qa_campaign_20261116";
await fs.mkdir(outputDir, { recursive: true });

const wb = Workbook.create();
const summary = wb.worksheets.add("Synthèse");
const cases = wb.worksheets.add("Cas de test");
const permissions = wb.worksheets.add("Permissions");
const notRun = wb.worksheets.add("Non exécutés");

const navy = "#0B1B2B";
const blue = "#1E5BB8";
const teal = "#0F766E";
const pale = "#EAF2F8";
const amber = "#FFF4CC";
const red = "#FDE8E7";
const gray = "#5B6573";

function title(sheet, text, width) {
  sheet.showGridLines = false;
  sheet.getRange(`A2:${width}2`).merge();
  sheet.getRange("A2").values = [[text]];
  sheet.getRange("A2").format = { font: { name: "Arial", size: 16, bold: true, color: navy } };
  sheet.getRange(`A3:${width}3`).merge();
  sheet.getRange("A3").values = [["MicroCred Goal Flow - environnement QA isolé - 16 novembre 2026"]];
  sheet.getRange("A3").format = { font: { name: "Arial", size: 10, italic: true, color: gray } };
}
function header(range) {
  range.format = { fill: navy, font: { name: "Arial", size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true };
  range.format.rowHeight = 30;
}
function tableStyle(sheet, range) {
  range.format.font = { name: "Arial", size: 10, color: "#1F2937" };
  range.format.verticalAlignment = "center";
  range.format.borders = { preset: "outside", style: "thin", color: "#CBD5E1" };
}

title(summary, "Rapport QA - Synthèse de campagne", "H");
summary.getRange("A5:B10").values = [
  ["État global", "VALIDATION PARTIELLE"],
  ["Environnement", "QA isolé, données synthétiques uniquement"],
  ["API smoke", "33 contrôles réussis / 0 échec"],
  ["Tests backend ciblés", "12 réussis; suite sécurité bloquée à la collecte"],
  ["Tests frontend", "Build réussi; 5 tests ScoreBreakdown réussis"],
  ["Validation navigateur", "Non exécutée : accès navigateur automatisé indisponible"],
];
summary.getRange("A5:A10").format = { fill: pale, font: { name: "Arial", size: 10, bold: true, color: navy } };
summary.getRange("B5").format = { fill: amber, font: { name: "Arial", size: 10, bold: true, color: "#8A4B00" } };
summary.getRange("A5:B10").format.borders = { preset: "all", style: "thin", color: "#CBD5E1" };
summary.getRange("A12:H12").merge();
summary.getRange("A12").values = [["Périmètre et preuve d'isolation"]];
summary.getRange("A12").format = { fill: teal, font: { name: "Arial", size: 11, bold: true, color: "#FFFFFF" } };
summary.getRange("A13:H17").values = [
  ["Base", "microcred_qa", "Volume", "microcred_qa_pgdata", "Réseau", "microcred_qa_internal", "Ports", "18000 / 15173 / 5432"],
  ["Données", "8 utilisateurs", "Agences", "3", "Agents", "3", "Crédits synthétiques", "6"],
  ["MCR_SAVING", "4 comptes synthétiques", "Imports", "1 CURRENT_STATE + 1 MCR_SAVING", "Données métier", "Aucune donnée existante lue/modifiée", ""],
  ["Garde-fou", "QA_MODE=1 + contrôle du nom de base dans qa_seed.py", "Services normaux", "Non redémarrés par cette campagne", "Volumes normaux", "Non montés", ""],
  ["Exécution", "docker-compose.qa.yml exclusivement", "Navigation", "Vérification UI non disponible", "Décision", "Ne pas valider exhaustivement sans campagne navigateur", ""],
];
tableStyle(summary, summary.getRange("A13:H17"));
summary.getRange("A13:H17").format.wrapText = true;
summary.getRange("A13:H17").format.borders = { preset: "all", style: "thin", color: "#D8E0E8" };
summary.getRange("A20:H20").merge();
summary.getRange("A20").values = [["Anomalies, limites et recommandations"]];
summary.getRange("A20").format = { fill: navy, font: { name: "Arial", size: 11, bold: true, color: "#FFFFFF" } };
summary.getRange("A21:H24").values = [
  ["QA-001", "BLOQUÉ", "tests/test_security_controls.py", "Collecte impossible: sqlite3 OperationalError 'database schema has changed'. Le test configure SQLite; ce n'est pas un échec de l'API QA PostgreSQL.", "Réparer l'isolation SQLite de cette suite puis relancer."],
  ["QA-002", "NON EXÉCUTÉ", "UI / responsive", "Le navigateur automatisable n'était pas disponible dans la session. Aucun scénario visuel, tactile ou responsive n'est déclaré réussi.", "Exécuter Playwright ou navigateur connecté sur les comptes QA."],
  ["QA-003", "NON EXÉCUTÉ", "Imports et CRUD complets", "Jeu de données et endpoints disponibles, mais aucun import/CRUD destructif n'a été lancé pendant cette première campagne.", "Exécuter le plan détaillé dans l'onglet Non exécutés."],
  ["QA-004", "AVERTISSEMENT", "Build frontend", "Build réussi avec avertissement de bundle > 500 kB; aucun échec fonctionnel associé.", "Traiter séparément comme dette de performance si prioritaire."],
];
summary.getRange("A21:E24").format.wrapText = true;
summary.getRange("A21:E24").format.borders = { preset: "all", style: "thin", color: "#E5E7EB" };
summary.getRange("B21:B24").format = { fill: red, font: { name: "Arial", size: 10, bold: true, color: "#991B1B" } };
for (const [col, width] of [["A", 18], ["B", 19], ["C", 30], ["D", 62], ["E", 45], ["F", 18], ["G", 21], ["H", 24]]) summary.getRange(`${col}:${col}`).format.columnWidth = width;

title(cases, "Cas de test et résultats", "J");
const caseRows = [
  ["QA-API-001", "Authentification", "Healthcheck QA", "GET /health", "QA isolé actif", "200", "200", "PASS", "Automatisé", "54.6 ms"],
  ["QA-API-002", "Authentification", "Connexion par rôle", "8 rôles réels", "Chaque connexion est acceptée", "200", "200 x8", "PASS", "Automatisé", "Cookies de session"],
  ["QA-API-003", "Permissions", "Règles Planning", "SUPER_ADMIN", "Lecture autorisée", "200", "200", "PASS", "Automatisé", "Endpoint /planning/rules"],
  ["QA-API-004", "Permissions", "Règles Planning", "7 autres rôles", "Accès refusé", "403", "403 x7", "PASS", "Automatisé", "Contrôle serveur"],
  ["QA-API-005", "Permissions", "MCR_SAVING", "SUPPORT", "Accès refusé", "403", "403", "PASS", "Automatisé", "Contrôle serveur"],
  ["QA-API-006", "Permissions", "MCR_SAVING", "Profils de lecture", "Résumé accessible au périmètre", "200", "200 x7", "PASS", "Automatisé", "Données synthétiques"],
  ["QA-BE-001", "Backend", "Services MCR_SAVING", "tests/test_savings_accounts.py", "Suite ciblée verte", "12 tests", "12 passés", "PASS", "Automatisé", "16.24 s"],
  ["QA-BE-002", "Backend", "Contrôles sécurité", "tests/test_security_controls.py", "Collecte de la suite", "Exécutable", "Erreur collecte", "BLOQUÉ", "Automatisé", "SQLite schema changed"],
  ["QA-FE-001", "Frontend", "Build production", "npm run build", "Compilation", "Succès", "Succès", "PASS", "Automatisé", "Avertissement bundle >500 kB"],
  ["QA-FE-002", "Frontend", "ScoreBreakdown", "npm run test:score-breakdown", "Robustesse null/incomplet", "5 tests", "5 passés", "PASS", "Automatisé", "131 ms"],
  ["QA-UI-001", "Dashboard", "KPI, filtres et graphiques", "Desktop/tablette/mobile", "Affichage réel", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "Manuel/Playwright", "Navigateur indisponible"],
  ["QA-UI-002", "Planning", "Planning mensuel/hebdo", "Rôles et semaines", "Flux réel", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "Manuel/Playwright", "Navigateur indisponible"],
  ["QA-IMP-001", "Imports", "MCR XLSX/CSV", "Valide et invalide", "Validation + rollback", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "API/UI", "Aucun import lancé"],
  ["QA-IMP-002", "Imports", "MCR_SAVING remplacement", "Deux snapshots", "Atomicité + unicité", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "API/UI", "Aucun import lancé"],
  ["QA-IMP-003", "Imports", "SCHEDULE XLSX/CSV", "Valide et invalide", "Validation + rapprochement", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "API/UI", "Aucun import lancé"],
  ["QA-CRUD-001", "Utilisateurs", "CRUD / rôles / protection", "SUPER_ADMIN + non-admin", "Persistance + refus", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "API/UI", "Aucune mutation QA"],
  ["QA-CRUD-002", "Objectifs", "Création/modification/lecture", "Agence + GP", "Périmètre + valeurs", "Réussi", "Non exécuté", "NON EXÉCUTÉ", "API/UI", "Aucune mutation QA"],
  ["QA-SEC-001", "Sécurité", "URL directes / endpoints sensibles", "Tous rôles", "403/401 cohérents", "Réussi", "Partiel", "PARTIEL", "API", "2 endpoints critiques seulement"],
];
cases.getRange("A5:J5").values = [["ID", "Domaine", "Scénario", "Données/profil", "Attendu", "Référence", "Résultat", "Statut", "Mode", "Preuve / remarque"]];
header(cases.getRange("A5:J5"));
cases.getRange(`A6:J${5 + caseRows.length}`).values = caseRows;
tableStyle(cases, cases.getRange(`A6:J${5 + caseRows.length}`));
cases.getRange(`A6:J${5 + caseRows.length}`).format.wrapText = true;
cases.getRange(`A6:J${5 + caseRows.length}`).format.borders = { preset: "all", style: "thin", color: "#E5E7EB" };
cases.getRange(`H6:H${5 + caseRows.length}`).conditionalFormats.add("containsText", { text: "PASS", format: { fill: "#DCFCE7", font: { bold: true, color: "#166534" } } });
cases.getRange(`H6:H${5 + caseRows.length}`).conditionalFormats.add("containsText", { text: "BLOQUÉ", format: { fill: red, font: { bold: true, color: "#991B1B" } } });
cases.getRange(`H6:H${5 + caseRows.length}`).conditionalFormats.add("containsText", { text: "NON EXÉCUTÉ", format: { fill: amber, font: { bold: true, color: "#8A4B00" } } });
cases.freezePanes.freezeRows(5);
for (const [col, width] of [["A", 15], ["B", 16], ["C", 28], ["D", 24], ["E", 30], ["F", 15], ["G", 18], ["H", 16], ["I", 18], ["J", 30]]) cases.getRange(`${col}:${col}`).format.columnWidth = width;

title(permissions, "Matrice de permissions - contrôles exécutés", "G");
permissions.getRange("A5:G5").values = [["Rôle", "Connexion", "GET /auth/me", "GET /savings/summary", "GET /planning/rules", "Résultat", "Observations"]];
header(permissions.getRange("A5:G5"));
const permissionRows = [
  ["SUPER_ADMIN", "200", "200", "200", "200", "PASS", "Accès règles confirmé"],
  ["ADMIN", "200", "200", "200", "403", "PASS", "Règles refusées"],
  ["SUPPORT", "200", "200", "403", "403", "PASS", "Lecture savings refusée"],
  ["COMMITTEE_MEMBER", "200", "200", "200", "403", "PASS", "Règles refusées"],
  ["PORTFOLIO_MANAGER", "200", "200", "200", "403", "PASS", "Compte GP synthétique lié"],
  ["AGENCY_MANAGER", "200", "200", "200", "403", "PASS", "Périmètre agence synthétique"],
  ["REGIONAL_MANAGER_NORD", "200", "200", "200", "403", "PASS", "Périmètre régional à approfondir"],
  ["REGIONAL_MANAGER_SUD", "200", "200", "200", "403", "PASS", "Périmètre régional à approfondir"],
];
permissions.getRange("A6:G13").values = permissionRows;
tableStyle(permissions, permissions.getRange("A6:G13"));
permissions.getRange("A6:G13").format.borders = { preset: "all", style: "thin", color: "#E5E7EB" };
permissions.getRange("F6:F13").format = { fill: "#DCFCE7", font: { name: "Arial", size: 10, bold: true, color: "#166534" } };
permissions.getRange("A16:G16").merge();
permissions.getRange("A16").values = [["Cette matrice est un échantillon contrôlé. Elle ne remplace pas la validation exhaustive de tous les 175 endpoints inventoriés."]];
permissions.getRange("A16").format = { fill: amber, font: { name: "Arial", size: 10, italic: true, color: "#8A4B00" }, wrapText: true };
for (const [col, width] of [["A", 25], ["B", 16], ["C", 16], ["D", 22], ["E", 22], ["F", 15], ["G", 38]]) permissions.getRange(`${col}:${col}`).format.columnWidth = width;

title(notRun, "Plan de poursuite QA - non exécuté ou bloqué", "F");
notRun.getRange("A5:F5").values = [["Priorité", "Domaine", "Scénario restant", "Préconditions QA", "Critère de sortie", "État"]];
header(notRun.getRange("A5:F5"));
const notRunRows = [
  ["P0", "Stabilité tests", "Corriger l'initialisation SQLite de test_security_controls.py puis relancer", "Aucune modification métier", "Suite collectée et résultats distingués", "BLOQUÉ"],
  ["P0", "UI réelle", "Login QA et parcours Dashboard, Planning, TAEG, MCR_SAVING", "Playwright/Chrome connecté", "Captures + console sans erreur bloquante", "NON EXÉCUTÉ"],
  ["P0", "Imports", "MCR/MCR_SAVING/SCHEDULE XLSX et CSV: valide, invalide, doublon, rollback", "Fichiers synthétiques", "Base QA cohérente après chaque scénario", "NON EXÉCUTÉ"],
  ["P1", "Permissions", "Tester 175 endpoints par rôle et URL directe", "Matrice attendue validée", "401/403/200 tracés", "NON EXÉCUTÉ"],
  ["P1", "CRUD", "Objectifs, utilisateurs, planification, missions, TAEG", "Transactions QA réversibles", "Création/modification/suppression contrôlées", "NON EXÉCUTÉ"],
  ["P1", "Exports", "Excel/PDF/Word: contenu complet, filtres, droits", "Données synthétiques suffisantes", "Fichiers vérifiés par lecture", "NON EXÉCUTÉ"],
  ["P2", "Responsive", "390, 430, 768, 1024, 1366, 1920 px", "Navigateur disponible", "Aucun scroll horizontal ni contenu caché", "NON EXÉCUTÉ"],
  ["P2", "Performance", "Temps endpoints et gros volumes", "Jeux synthétiques volumineux", "Mesures répétables et comparables", "NON EXÉCUTÉ"],
];
notRun.getRange(`A6:F${5 + notRunRows.length}`).values = notRunRows;
tableStyle(notRun, notRun.getRange(`A6:F${5 + notRunRows.length}`));
notRun.getRange(`A6:F${5 + notRunRows.length}`).format.wrapText = true;
notRun.getRange(`A6:F${5 + notRunRows.length}`).format.borders = { preset: "all", style: "thin", color: "#E5E7EB" };
notRun.getRange(`F6:F${5 + notRunRows.length}`).format = { fill: amber, font: { name: "Arial", size: 10, bold: true, color: "#8A4B00" } };
for (const [col, width] of [["A", 12], ["B", 20], ["C", 44], ["D", 35], ["E", 40], ["F", 18]]) notRun.getRange(`${col}:${col}`).format.columnWidth = width;

for (const sheet of [summary, cases, permissions, notRun]) {
  sheet.getUsedRange().format.verticalAlignment = "center";
}
wb.recalculate();
const inspection = await wb.inspect({ kind: "table", range: "Synthèse!A5:H24", include: "values,formulas", tableMaxRows: 24, tableMaxCols: 8 });
console.log(inspection.ndjson);
const errorScan = await wb.inspect({ kind: "match", searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!", options: { useRegex: true, maxResults: 100 } });
console.log(errorScan.ndjson);
for (const [sheetName, range, fileName] of [
  ["Synthèse", "A1:H24", "qa_summary_preview.png"],
  ["Cas de test", "A1:J23", "qa_cases_preview.png"],
  ["Permissions", "A1:G16", "qa_permissions_preview.png"],
  ["Non exécutés", "A1:F13", "qa_not_run_preview.png"],
]) {
  const preview = await wb.render({ sheetName, range, scale: 1.2, format: "png" });
  await fs.writeFile(`${outputDir}/${fileName}`, new Uint8Array(await preview.arrayBuffer()));
}
const xlsx = await SpreadsheetFile.exportXlsx(wb);
await xlsx.save(`${outputDir}/MicroCred_QA_2026-11-16.xlsx`);
