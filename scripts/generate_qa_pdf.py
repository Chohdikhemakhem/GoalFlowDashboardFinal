from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

OUT = Path("outputs/qa_campaign_20261116/MicroCred_QA_2026-11-16.pdf")
OUT.parent.mkdir(parents=True, exist_ok=True)

styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name="TitleQA", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=21, leading=25, textColor=colors.HexColor("#0B1B2B"), alignment=TA_LEFT, spaceAfter=8))
styles.add(ParagraphStyle(name="HQA", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=13, leading=16, textColor=colors.HexColor("#0B1B2B"), spaceBefore=10, spaceAfter=6))
styles.add(ParagraphStyle(name="BodyQA", parent=styles["BodyText"], fontName="Helvetica", fontSize=9.5, leading=13, textColor=colors.HexColor("#1F2937"), spaceAfter=6))
styles.add(ParagraphStyle(name="SmallQA", parent=styles["BodyText"], fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor("#334155")))
styles.add(ParagraphStyle(name="TableHeadQA", parent=styles["BodyText"], fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=colors.white))

def p(text, style="SmallQA"):
    return Paragraph(str(text), styles[style])
def h(text):
    return p(text, "TableHeadQA")

def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(colors.HexColor("#CBD5E1")); canvas.line(1.5*cm, 1.2*cm, 19.5*cm, 1.2*cm)
    canvas.setFillColor(colors.HexColor("#64748B")); canvas.setFont("Helvetica", 8)
    canvas.drawString(1.5*cm, 0.75*cm, "MicroCred Goal Flow - Rapport QA isolé")
    canvas.drawRightString(19.5*cm, 0.75*cm, f"Page {doc.page}")
    canvas.restoreState()

story=[]
story += [Paragraph("Rapport QA - Audit fonctionnel et non-régression", styles["TitleQA"]), Paragraph("MicroCred Goal Flow | Campagne initiale du 16 novembre 2026", styles["BodyQA"])]
status = Table([[p("État global"), p("VALIDATION PARTIELLE")], [p("Décision"), p("Ne pas déclarer l'application entièrement validée.")], [p("Motif"), p("Les contrôles API et de compilation sont concluants, mais la validation navigateur, les imports complets, les CRUD et la totalité des permissions restent à exécuter.")]], colWidths=[4.0*cm, 14.0*cm])
status.setStyle(TableStyle([("BACKGROUND",(0,0),(0,-1),colors.HexColor("#EAF2F8")),("BACKGROUND",(1,0),(1,0),colors.HexColor("#FFF4CC")),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("FONTNAME",(0,1),(0,-1),"Helvetica-Bold"),("FONTSIZE",(0,0),(-1,-1),9),("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),7),("RIGHTPADDING",(0,0),(-1,-1),7),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
story += [status, Spacer(1,10), Paragraph("1. Isolation et données", styles["HQA"]), Paragraph("La campagne a utilisé uniquement docker-compose.qa.yml : base microcred_qa, volume microcred_qa_pgdata, réseau microcred_qa_internal et ports 18000, 15173 et 5432. Le seed refuse de démarrer sans QA_MODE=1 et sans nom de base microcred_qa. Aucune commande de campagne n'a ciblé la base, le volume ou les services normaux.", styles["BodyQA"])]
isol = Table([[h("Donnée QA"), h("Volume")], [p("Utilisateurs / rôles"), p("8 / 8 rôles réels")], [p("Agences / agents"), p("3 / 3")], [p("Crédits synthétiques"), p("6")], [p("Comptes MCR_SAVING synthétiques"), p("4")], [p("Snapshots"), p("1 CURRENT_STATE + 1 MCR_SAVING")]], colWidths=[9*cm,9*cm])
isol.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#0B1B2B")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),("FONTSIZE",(0,0),(-1,-1),9),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#F8FAFC")]),("LEFTPADDING",(0,0),(-1,-1),7),("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
story += [isol, Paragraph("2. Résultats réellement exécutés", styles["HQA"])]
executed = Table([[h("Contrôle"), h("Résultat"), h("Preuve")], [p("Smoke API"), p("33 réussites, 0 échec"), p("health, authentification, /auth/me, MCR_SAVING, règles Planning")], [p("Permissions"), p("SUPER_ADMIN autorisé aux règles; 7 autres rôles refusés; SUPPORT refusé sur MCR_SAVING"), p("HTTP 200/403 attendus")], [p("Backend ciblé"), p("12 tests passés"), p("tests/test_savings_accounts.py")], [p("Frontend"), p("Build production réussi; 5 tests passés"), p("npm run build; npm run test:score-breakdown")], [p("Qualité diff"), p("git diff --check réussi"), p("Aucune erreur d'espace détectée")]], colWidths=[4*cm,5*cm,9*cm])
executed.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#0B1B2B")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),("FONTSIZE",(0,0),(-1,-1),8.5),("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
story += [executed, PageBreak(), Paragraph("3. Anomalies et limites", styles["HQA"])]
issues = Table([[h("ID"), h("Niveau"), h("Constat"), h("Suite")], [p("QA-001"), p("Bloqué"), p("tests/test_security_controls.py ne se collecte pas : sqlite3 OperationalError 'database schema has changed'."), p("Corriger l'initialisation SQLite de test sans modifier le métier puis relancer.")], [p("QA-002"), p("Non exécuté"), p("Le navigateur automatisable n'était pas disponible. Aucun test UI, console, responsive ou tactile n'est déclaré passé."), p("Brancher Playwright/Chrome et exécuter le plan de l'Excel.")], [p("QA-003"), p("Non exécuté"), p("Imports MCR, MCR_SAVING et SCHEDULE, exports et CRUD ne sont pas encore joués."), p("Utiliser les fichiers synthétiques et le plan de poursuite.")], [p("QA-004"), p("Avertissement"), p("Build frontend réussi avec chunk principal supérieur à 500 kB."), p("Évaluer séparément si une optimisation de chargement est requise.")]], colWidths=[1.8*cm,2.5*cm,8.5*cm,5.2*cm])
issues.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#0B1B2B")),("TEXTCOLOR",(0,0),(-1,0),colors.white),("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"),("GRID",(0,0),(-1,-1),0.35,colors.HexColor("#CBD5E1")),("FONTSIZE",(0,0),(-1,-1),8.5),("VALIGN",(0,0),(-1,-1),"TOP"),("BACKGROUND",(0,1),(-1,3),colors.HexColor("#FFF8E6")),("LEFTPADDING",(0,0),(-1,-1),6),("RIGHTPADDING",(0,0),(-1,-1),6),("TOPPADDING",(0,0),(-1,-1),6),("BOTTOMPADDING",(0,0),(-1,-1),6)]))
story += [issues, Paragraph("4. Inventaire et couverture", styles["HQA"]), Paragraph("L'inventaire statique a identifié 17 routeurs API et 175 décorateurs de routes dans backend/app/api/v1. L'ensemble n'a pas été exécuté : la matrice complète et les priorités de reprise sont fournies dans le classeur QA. Les domaines inventoriés comprennent auth, imports, metrics, savings, targets, users, reports, TAEG/TEG, restructurés, planning, ordres de mission, réclamations, rapprochement et visibilité des modules.", styles["BodyQA"]), Paragraph("5. Conclusion", styles["HQA"]), Paragraph("La plateforme QA est opérationnelle et isolée; les contrôles automatisés réalisés sont positifs. La validation est néanmoins partielle : la campagne ne couvre pas encore la totalité des parcours métier ni le rendu visuel. Les données métier existantes n'ont pas été supprimées, réinitialisées, importées ou modifiées par les opérations QA décrites ici.", styles["BodyQA"])]

doc = SimpleDocTemplate(str(OUT), pagesize=A4, rightMargin=1.5*cm, leftMargin=1.5*cm, topMargin=1.4*cm, bottomMargin=1.6*cm)
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(OUT)
