"""Generate the MicroCred Goal Flow architecture diagrams.

The SVG files are the editable vector masters. PyMuPDF is used only to render
the presentation PNGs and one-page landscape PDFs from those SVG masters.
No application code or business data is read or modified by this script.
"""

from __future__ import annotations

import base64
import html
import textwrap
from pathlib import Path

import pymupdf


ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
LOGO = ROOT / "frontend" / "public" / "Logoquadri.png"
WIDTH = 1920
HEIGHT = 1200

NAVY = "#0B1B2B"
NAVY_2 = "#132A43"
BLUE = "#1E5BB8"
BLUE_SOFT = "#EAF2FF"
CYAN = "#18A6A6"
CYAN_SOFT = "#E8F8F7"
TEAL = "#0F766E"
GREEN = "#16815D"
GREEN_SOFT = "#E9F8F1"
AMBER = "#B66A11"
AMBER_SOFT = "#FFF4E3"
RED = "#B13A43"
RED_SOFT = "#FCECEE"
INK = "#19324A"
MUTED = "#60758A"
BORDER = "#CBD8E5"
BG = "#F4F7FB"
WHITE = "#FFFFFF"
SLATE = "#E8EEF5"


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


class Svg:
    def __init__(self, title: str, subtitle: str, badge: str):
        self.parts: list[str] = []
        self.parts.append(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="title desc">'
        )
        self.parts.append(f"<title id=\"title\">{esc(title)}</title>")
        self.parts.append(f"<desc id=\"desc\">{esc(subtitle)}</desc>")
        self.parts.append(
            """
<defs>
  <filter id="shadow" x="-20%" y="-20%" width="140%" height="140%">
    <feDropShadow dx="0" dy="5" stdDeviation="8" flood-color="#0B1B2B" flood-opacity="0.12"/>
  </filter>
  <marker id="arrow-blue" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#1E5BB8"/></marker>
  <marker id="arrow-teal" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#18A6A6"/></marker>
  <marker id="arrow-gray" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#8799AA"/></marker>
  <style>
    text { font-family: "Segoe UI", Arial, sans-serif; }
    .title { font-size: 34px; font-weight: 750; fill: #FFFFFF; letter-spacing: .2px; }
    .subtitle { font-size: 18px; font-weight: 400; fill: #D8E6F2; }
    .section { font-size: 20px; font-weight: 700; fill: #19324A; }
    .card-title { font-size: 17px; font-weight: 700; fill: #19324A; }
    .card-text { font-size: 14px; font-weight: 450; fill: #60758A; }
    .small { font-size: 12.5px; font-weight: 500; fill: #60758A; }
    .tiny { font-size: 11.5px; font-weight: 500; fill: #60758A; }
  </style>
</defs>
"""
        )
        self.rect(0, 0, WIDTH, HEIGHT, BG, radius=0)
        self.rect(0, 0, WIDTH, 120, NAVY, radius=0)
        if LOGO.exists():
            data = base64.b64encode(LOGO.read_bytes()).decode("ascii")
            self.rect(48, 25, 120, 70, WHITE, stroke="#D5E1EB", radius=14)
            self.parts.append(
                f'<image href="data:image/png;base64,{data}" x="58" y="31" width="100" height="58" preserveAspectRatio="xMidYMid meet"/>'
            )
        self.text(195, 52, title, 34, WHITE, weight=750)
        self.text(195, 83, subtitle, 18, "#D8E6F2")
        self.rect(1630, 35, 242, 42, "#163A5B", stroke="#2B5678", radius=21)
        self.text(1751, 61, badge, 14, "#BFE9E8", weight=650, anchor="middle")

    def rect(self, x, y, w, h, fill=WHITE, stroke="none", radius=14, sw=1.5, shadow=False, dash=None):
        attrs = [
            f'x="{x}"', f'y="{y}"', f'width="{w}"', f'height="{h}"',
            f'rx="{radius}"', f'fill="{fill}"', f'stroke="{stroke}"', f'stroke-width="{sw}"',
        ]
        if shadow:
            attrs.append('filter="url(#shadow)"')
        if dash:
            attrs.append(f'stroke-dasharray="{dash}"')
        self.parts.append(f"<rect {' '.join(attrs)}/>")

    def line(self, x1, y1, x2, y2, color=BLUE, sw=3, arrow=True, dash=None, opacity=1.0):
        attrs = [
            f'x1="{x1}"', f'y1="{y1}"', f'x2="{x2}"', f'y2="{y2}"',
            f'stroke="{color}"', f'stroke-width="{sw}"', 'fill="none"', f'opacity="{opacity}"',
        ]
        if arrow:
            marker = "arrow-teal" if color == CYAN else "arrow-gray" if color == "#8799AA" else "arrow-blue"
            attrs.append(f'marker-end="url(#{marker})"')
        if dash:
            attrs.append(f'stroke-dasharray="{dash}"')
        self.parts.append(f"<line {' '.join(attrs)}/>")

    def path(self, d, color=BLUE, sw=3, arrow=True, dash=None, opacity=1.0):
        attrs = [f'd="{d}"', f'stroke="{color}"', f'stroke-width="{sw}"', 'fill="none"', f'opacity="{opacity}"']
        if arrow:
            marker = "arrow-teal" if color == CYAN else "arrow-gray" if color == "#8799AA" else "arrow-blue"
            attrs.append(f'marker-end="url(#{marker})"')
        if dash:
            attrs.append(f'stroke-dasharray="{dash}"')
        self.parts.append(f"<path {' '.join(attrs)}/>")

    def circle(self, cx, cy, r, fill, stroke="none", sw=1.5):
        self.parts.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def text(self, x, y, value, size=16, color=INK, weight=500, anchor="start", opacity=1.0):
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" '
            f'text-anchor="{anchor}" opacity="{opacity}">{esc(value)}</text>'
        )

    def text_block(self, x, y, value, width_chars=34, size=14, color=MUTED, weight=450, line_height=None, anchor="start", max_lines=5):
        line_height = line_height or size * 1.35
        lines: list[str] = []
        for paragraph in str(value).split("\n"):
            lines.extend(textwrap.wrap(paragraph, width=width_chars, break_long_words=False, break_on_hyphens=False) or [""])
        lines = lines[:max_lines]
        self.parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">'
        )
        for idx, line in enumerate(lines):
            dy = 0 if idx == 0 else line_height
            self.parts.append(f'<tspan x="{x}" dy="{dy}">{esc(line)}</tspan>')
        self.parts.append("</text>")

    def section_header(self, x, y, w, label, index, tone=BLUE):
        self.circle(x + 20, y + 20, 15, tone)
        self.text(x + 20, y + 25, index, 13, WHITE, weight=750, anchor="middle")
        self.text(x + 45, y + 26, label, 20, INK, weight=750)
        self.line(x + 45, y + 39, x + w - 10, y + 39, BORDER, sw=1, arrow=False)

    def card(self, x, y, w, h, title, lines, tone=BLUE, fill=WHITE, icon=None, title_size=16, shadow=False):
        self.rect(x, y, w, h, fill, stroke=BORDER, radius=14, shadow=shadow)
        self.rect(x, y, 6, h, tone, stroke="none", radius=3)
        tx = x + 22
        if icon:
            self.circle(x + 31, y + 30, 16, tone)
            self.text(x + 31, y + 35, icon, 13, WHITE, weight=750, anchor="middle")
            tx = x + 57
        self.text(tx, y + 28, title, title_size, INK, weight=700)
        if isinstance(lines, str):
            lines = [lines]
        for idx, line in enumerate(lines):
            self.text_block(x + 22, y + 52 + idx * 20, line, width_chars=max(18, int(w / 8.5)), size=12.5, color=MUTED, max_lines=2)

    def footer(self, left_text: str, right_text: str):
        self.line(48, 1152, 1872, 1152, BORDER, sw=1, arrow=False)
        self.text(48, 1180, left_text, 12.5, MUTED)
        self.text(1872, 1180, right_text, 12.5, MUTED, anchor="end")

    def save(self, path: Path):
        self.parts.append("</svg>")
        path.write_text("\n".join(self.parts) + "\n", encoding="utf-8")


def logical_svg(path: Path):
    s = Svg(
        "MICROCRED GOAL FLOW — ARCHITECTURE LOGIQUE",
        "Organisation fonctionnelle, services métier et circulation des données",
        "VUE FONCTIONNELLE • ÉTAT ACTUEL",
    )

    # Main layer containers.
    containers = [
        (40, 150, 300, 680, "01", "ACTEURS & PÉRIMÈTRES", BLUE_SOFT, BLUE),
        (365, 150, 650, 680, "02", "EXPÉRIENCE & MODULES", WHITE, CYAN),
        (1040, 150, 500, 680, "03", "SERVICES MÉTIER", WHITE, BLUE),
        (1565, 150, 315, 680, "04", "DONNÉES & RÉFÉRENTIELS", WHITE, GREEN),
    ]
    for x, y, w, h, idx, title, fill, tone in containers:
        s.rect(x, y, w, h, fill, stroke=BORDER, radius=20, shadow=True)
        s.section_header(x + 12, y + 10, w - 24, title, idx, tone)

    # Actors.
    actor_cards = [
        ("Gouvernance globale", ["SUPER_ADMIN · ADMIN", "COMMITTEE_MEMBER"], "GA", NAVY),
        ("Pilotage régional", ["REGIONAL_MANAGER_NORD", "REGIONAL_MANAGER_SUD"], "RR", BLUE),
        ("Pilotage agence", ["AGENCY_MANAGER", "Périmètre agence"], "CA", CYAN),
        ("Gestion portefeuille", ["PORTFOLIO_MANAGER", "Périmètre agent / portefeuille"], "GP", GREEN),
        ("Support opérationnel", ["SUPPORT", "Importation + Utilisateurs"], "SU", AMBER),
    ]
    ay = 220
    for title, lines, icon, tone in actor_cards:
        s.card(62, ay, 256, 103, title, lines, tone=tone, fill=WHITE, icon=icon, title_size=15)
        ay += 116
    s.rect(62, 790, 256, 24, "#E1EAF3", radius=12)
    s.text(190, 807, "RBAC + agence + région + agent", 12, INK, weight=650, anchor="middle")

    # Presentation modules (3 x 4 grid).
    modules = [
        ("Dashboard & KPI", "Encours · PAR · performance", "KP", BLUE),
        ("Restructurés / consolidés", "Suivi opérationnel actif", "RC", CYAN),
        ("Crédits Orpheline", "Classification GP actif", "OR", AMBER),
        ("Planning & visites", "Semaine · calendrier · actions", "PL", BLUE),
        ("Ordres de mission", "Génération DOCX · matricules", "OM", CYAN),
        ("Importation MCR", "CURRENT_STATE · historiques", "IM", GREEN),
        ("Utilisateurs & GP actifs", "Comptes · rôles · lifecycle", "US", BLUE),
        ("Objectifs & baisse PAR", "Cibles agence / agent", "OB", CYAN),
        ("TAEG & simulateur TEG", "Analyse · règles · simulation", "TG", GREEN),
        ("Rapports & exports", "Excel · PDF · téléchargements", "EX", AMBER),
        ("Configuration", "Visibilité modules · limites ACM", "CF", BLUE),
        ("Bonus", "Feature flag · SUPER_ADMIN", "BO", "#7B61A8"),
    ]
    mx0, my0 = 388, 220
    mw, mh, gx, gy = 194, 126, 16, 15
    for idx, (title, body, icon, tone) in enumerate(modules):
        col, row = idx % 3, idx // 3
        x, y = mx0 + col * (mw + gx), my0 + row * (mh + gy)
        s.card(x, y, mw, mh, title, body, tone=tone, fill="#FCFEFF", icon=icon, title_size=14)

    # Business services.
    services = [
        ("Identité, sessions & autorisation", "JWT/cookies · rôles · visibilité · périmètre", "ID", NAVY),
        ("Imports, validation & réconciliation", "MCR Excel · batches · GP · contrats restructurés", "IN", GREEN),
        ("KPI, risque & objectifs", "Daily metrics · PAR · TAEG/TEG · targets", "KP", BLUE),
        ("Planning opérationnel", "Génération · scoring · visites · scheduler · alertes", "PL", CYAN),
        ("Agents & référentiels", "GP actifs · lifecycle · agences · matricules", "AG", AMBER),
        ("Reporting & documents", "Exports Excel/PDF · ordres de mission DOCX", "RP", "#7B61A8"),
    ]
    sy = 220
    for title, body, icon, tone in services:
        s.card(1062, sy, 456, 88, title, body, tone=tone, fill="#FCFEFF", icon=icon, title_size=15)
        sy += 98

    # Data domains.
    data_cards = [
        ("Identités", "users · roles · tokens\nagents · agencies · matricules", BLUE),
        ("Portefeuille MCR", "import_batches · loans_raw\nsnapshots · daily_metrics", GREEN),
        ("Pilotage", "targets · PAR targets\nbonus · module visibility", CYAN),
        ("Planning", "weeks · items · actions\nvisites · alertes · missions", AMBER),
        ("Analyses & audit", "restructured · TAEG/TEG\nlogin/support/lifecycle audits", "#7B61A8"),
    ]
    dy = 220
    for title, body, tone in data_cards:
        s.card(1587, dy, 271, 105, title, body, tone=tone, fill="#FCFEFF", title_size=15)
        dy += 116

    # Cross-layer arrows.
    s.line(340, 490, 365, 490, BLUE, sw=4)
    s.text(352, 474, "accès", 11.5, BLUE, weight=650, anchor="middle")
    s.line(1015, 490, 1040, 490, CYAN, sw=4)
    s.text(1028, 474, "appels", 11.5, TEAL, weight=650, anchor="middle")
    s.line(1540, 490, 1565, 490, GREEN, sw=4)
    s.text(1552, 474, "lecture / écriture", 11, GREEN, weight=650, anchor="middle")

    # End-to-end flow band.
    s.rect(40, 855, 1840, 270, WHITE, stroke=BORDER, radius=20, shadow=True)
    s.section_header(52, 865, 1816, "FLUX MÉTIER DE BOUT EN BOUT", "05", CYAN)
    flow = [
        ("1", "Fichier MCR", "Chargement Excel", "#EAF2FF", BLUE),
        ("2", "Contrôles", "Colonnes · dates · doublons", "#E8F8F7", CYAN),
        ("3", "Persistance", "Batch + lignes brutes", "#E9F8F1", GREEN),
        ("4", "Calculs", "KPI · PAR · risques · TAEG", "#FFF4E3", AMBER),
        ("5", "Planification", "Priorités · visites · missions", "#F1EDFA", "#7B61A8"),
        ("6", "Restitution", "Vues filtrées par périmètre", "#EAF2FF", BLUE),
        ("7", "Sorties", "Excel · PDF · DOCX · alertes", "#E8F8F7", CYAN),
    ]
    fx0, fy, fw, gap = 67, 940, 228, 27
    for idx, (num, title, body, fill, tone) in enumerate(flow):
        x = fx0 + idx * (fw + gap)
        s.rect(x, fy, fw, 130, fill, stroke=tone, radius=16)
        s.circle(x + 28, fy + 28, 16, tone)
        s.text(x + 28, fy + 33, num, 13, WHITE, weight=750, anchor="middle")
        s.text(x + 52, fy + 31, title, 16, INK, weight=700)
        s.text_block(x + 20, fy + 63, body, width_chars=24, size=12.5, color=MUTED, max_lines=3)
        if idx < len(flow) - 1:
            s.line(x + fw + 4, fy + 65, x + fw + gap - 4, fy + 65, CYAN, sw=3)

    s.text(67, 1095, "LÉGENDE", 12, INK, weight=750)
    s.line(145, 1090, 205, 1090, BLUE, sw=3)
    s.text(214, 1095, "Interaction utilisateur / API", 11.5, MUTED)
    s.line(430, 1090, 490, 1090, CYAN, sw=3)
    s.text(499, 1095, "Flux de traitement", 11.5, MUTED)
    s.line(665, 1090, 725, 1090, "#8799AA", sw=2, dash="7 6")
    s.text(734, 1095, "Intégration optionnelle", 11.5, MUTED)
    s.text(1848, 1095, "SUPER_ADMIN contourne la visibilité globale, jamais les contrôles métier.", 11.5, MUTED, anchor="end")

    s.footer("Source : dépôt Goal Flow analysé le 28/10/2026", "Architecture actuelle — sans données ni secrets")
    s.save(path)


def technical_svg(path: Path):
    s = Svg(
        "MICROCRED GOAL FLOW — ARCHITECTURE TECHNIQUE",
        "Composants logiciels, communications, données, sécurité et déploiement",
        "VUE TECHNIQUE • ÉTAT ACTUEL",
    )

    # Security strip.
    s.rect(40, 140, 1840, 76, NAVY_2, stroke="#274965", radius=18)
    sec_items = [
        ("AUTH", "JWT HS256 · accès 15 min · refresh 7 j"),
        ("SESSION", "Cookies HttpOnly/SameSite strict · rotation/révocation"),
        ("ACCÈS", "RBAC FastAPI · agence/région/agent · visibilité modules"),
        ("WEB", "CORS · CSP · anti-frame · nosniff · validation Pydantic"),
        ("SECRETS", "Variables d’environnement · aucune valeur exposée"),
    ]
    sx = 66
    for tag, label in sec_items:
        s.rect(sx, 158, 334, 40, "#183B5C", stroke="#315B7B", radius=10)
        s.text(sx + 14, 183, tag, 11.5, "#6FE4DC", weight=750)
        s.text(sx + 70, 183, label, 11.5, "#E5EFF7", weight=500)
        sx += 360

    # Runtime boundary.
    s.rect(40, 236, 1840, 674, "#EDF3F9", stroke="#AFC2D4", radius=22, dash="10 7")
    s.text(64, 270, "FRONTIÈRE D’EXÉCUTION DOCKER COMPOSE", 15, MUTED, weight=750)

    # User / browser.
    s.rect(66, 304, 210, 220, WHITE, stroke=BORDER, radius=18, shadow=True)
    s.circle(171, 354, 34, BLUE)
    s.text(171, 363, "UI", 18, WHITE, weight=750, anchor="middle")
    s.text(171, 413, "Navigateur utilisateur", 17, INK, weight=700, anchor="middle")
    s.text(171, 442, "Desktop · tablette · mobile", 12.5, MUTED, anchor="middle")
    s.rect(91, 466, 160, 34, BLUE_SOFT, stroke="#BFD2EB", radius=9)
    s.text(171, 488, "HTTP local / HTTPS cible", 12, BLUE, weight=650, anchor="middle")

    # Frontend container.
    s.rect(320, 285, 430, 545, WHITE, stroke="#9AB9DD", radius=20, shadow=True)
    s.rect(320, 285, 430, 64, BLUE, stroke="none", radius=20)
    s.rect(320, 329, 430, 20, BLUE, stroke="none", radius=0)
    s.text(346, 326, "FRONTEND WEB", 21, WHITE, weight=750)
    s.text(724, 326, "React 19.2.6", 13, "#DDEBFF", weight=650, anchor="end")
    s.card(344, 374, 382, 86, "Interface SPA", "main.jsx · modules Planning / TEG · CSS responsive", tone=BLUE, fill="#F8FBFF", icon="UI")
    s.card(344, 474, 382, 86, "Navigation & état", "État React · lazy loading · visibilité par rôle", tone=CYAN, fill="#F8FBFF", icon="ST")
    s.card(344, 574, 382, 96, "Client API", "Fetch natif · credentials include · refresh automatique · cache GET/session", tone=GREEN, fill="#F8FBFF", icon="AP")
    s.card(344, 684, 382, 96, "Présentation", "Recharts 3.8.1 · lucide-react 1.14.0 · exports téléchargés", tone=AMBER, fill="#F8FBFF", icon="CH")
    s.rect(344, 794, 382, 20, SLATE, radius=10)
    s.text(535, 809, "Build : Vite 8.0.12 · Node 22", 11.5, INK, weight=650, anchor="middle")

    # Backend container.
    s.rect(800, 285, 650, 545, WHITE, stroke="#7DBEC1", radius=20, shadow=True)
    s.rect(800, 285, 650, 64, TEAL, stroke="none", radius=20)
    s.rect(800, 329, 650, 20, TEAL, stroke="none", radius=0)
    s.text(826, 326, "BACKEND API", 21, WHITE, weight=750)
    s.text(1424, 326, "FastAPI 0.136.3 · Python 3.12", 13, "#D9F4F1", weight=650, anchor="end")
    s.card(824, 374, 285, 104, "Couche HTTP / API v1", "Routers auth · imports · metrics · planning · users · reports · TAEG/TEG", tone=BLUE, fill="#F7FCFC", icon="RT", title_size=15)
    s.card(1131, 374, 295, 104, "Schémas & dépendances", "Pydantic 2.10 · validation · get_current_user · require_roles", tone=CYAN, fill="#F7FCFC", icon="SC", title_size=15)
    s.card(824, 494, 285, 126, "Services métier", "Imports MCR · KPI/PAR · objectifs · GP actifs · Orpheline · restructurés · TAEG/TEG", tone=GREEN, fill="#F7FCFC", icon="SV", title_size=15)
    s.card(1131, 494, 295, 126, "Planning & automatisation", "Scoring · semaines · visites · missions · scheduler 60 s · alertes", tone=AMBER, fill="#F7FCFC", icon="PL", title_size=15)
    s.card(824, 636, 285, 126, "Persistance", "SQLAlchemy 2.0.36 · psycopg 3.2.3 · pool 8+2 · transactions", tone="#7B61A8", fill="#F7FCFC", icon="DB", title_size=15)
    s.card(1131, 636, 295, 126, "Fichiers & rapports", "pandas · openpyxl · calamine · ReportLab · python-docx", tone=RED, fill="#F7FCFC", icon="FI", title_size=15)
    s.rect(824, 785, 602, 29, SLATE, radius=11)
    s.text(1125, 805, "Uvicorn 0.34 · migrations additives au démarrage · docs désactivées en production", 11.5, INK, weight=650, anchor="middle")

    # Database container.
    s.rect(1500, 285, 354, 365, WHITE, stroke="#8DBA9D", radius=20, shadow=True)
    s.rect(1500, 285, 354, 64, GREEN, stroke="none", radius=20)
    s.rect(1500, 329, 354, 20, GREEN, stroke="none", radius=0)
    s.text(1526, 326, "POSTGRESQL", 21, WHITE, weight=750)
    s.text(1828, 326, "16-alpine", 13, "#DDF2E6", weight=650, anchor="end")
    db_groups = [
        ("Identité & accès", "users · agents · agencies · tokens · audits"),
        ("MCR & indicateurs", "import_batches · loans_raw · daily_metrics"),
        ("Pilotage", "targets · PAR targets · bonus · visibilité"),
        ("Planning", "weeks/items/actions · alertes · missions"),
        ("Analyses", "restructured · TAEG · TEG · mappings"),
    ]
    dby = 374
    for title, body in db_groups:
        s.text(1525, dby, title, 14, INK, weight=700)
        s.text_block(1525, dby + 22, body, width_chars=42, size=11.5, color=MUTED, max_lines=2)
        dby += 54
    s.rect(1525, 612, 304, 22, GREEN_SOFT, radius=10)
    s.text(1677, 628, "Volume persistant : pgdata / pgdata_prod", 11.5, GREEN, weight=650, anchor="middle")

    # File and external integration container.
    s.rect(1500, 675, 354, 195, WHITE, stroke="#D8B27C", radius=20, shadow=True)
    s.text(1524, 709, "FICHIERS & INTÉGRATIONS", 17, INK, weight=750)
    s.card(1522, 727, 310, 56, "Entrées", "MCR Excel · GP · échéanciers", tone=AMBER, fill="#FFFCF7", title_size=13)
    s.card(1522, 794, 310, 56, "Sorties", "Excel · PDF · DOCX · missions", tone=RED, fill="#FFFCF7", title_size=13)

    # Connections.
    s.line(276, 415, 320, 415, BLUE, sw=4)
    s.text(298, 396, "SPA", 11.5, BLUE, weight=700, anchor="middle")
    s.line(750, 520, 800, 520, CYAN, sw=4)
    s.text(775, 500, "/api/v1 JSON", 11.5, TEAL, weight=700, anchor="middle")
    s.line(1450, 530, 1500, 530, GREEN, sw=4)
    s.text(1475, 510, "SQL/TCP", 11.5, GREEN, weight=700, anchor="middle")
    s.path("M 1426 708 C 1465 708, 1465 760, 1500 760", AMBER, sw=3)
    s.text(1464, 700, "I/O", 11.5, AMBER, weight=700, anchor="middle")

    # Optional SMTP box and connection.
    s.rect(66, 574, 210, 116, AMBER_SOFT, stroke="#DEB879", radius=16, dash="7 5")
    s.text(171, 607, "SMTP externe", 16, INK, weight=700, anchor="middle")
    s.text(171, 635, "Alertes Planning", 12.5, MUTED, anchor="middle")
    s.text(171, 660, "Optionnel · configuré par env", 11.5, AMBER, weight=650, anchor="middle")
    s.path("M 276 632 C 292 632, 292 890, 730 890 C 930 890, 1010 830, 1130 830", "#8799AA", sw=2.5, dash="7 6")

    # Port labels.
    s.rect(93, 725, 156, 72, NAVY_2, stroke="#315B7B", radius=12)
    s.text(171, 751, "Ports locaux", 12.5, "#A7DCD8", weight=700, anchor="middle")
    s.text(171, 774, "5173 · 8000 · 5432 · 8080", 12, WHITE, weight=650, anchor="middle")

    # Deployment band.
    s.rect(40, 936, 1840, 190, WHITE, stroke=BORDER, radius=20, shadow=True)
    s.section_header(52, 946, 1816, "ENVIRONNEMENTS DE DÉPLOIEMENT", "06", BLUE)
    deploy_cards = [
        (67, "LOCAL / DÉVELOPPEMENT", ["Vite :5173 · FastAPI :8000 --reload", "PostgreSQL :5432 · Adminer :8080", "Bind mounts backend/frontend · volume pgdata"], BLUE, BLUE_SOFT),
        (664, "PRODUCTION-STYLE CONFIGURÉE", ["Nginx non privilégié :8080 · assets statiques", "FastAPI :8000 sans reload · utilisateur non-root", "PostgreSQL + pgdata_prod · volume mission_orders"], GREEN, GREEN_SOFT),
        (1261, "PÉRIMÈTRE À CONFIRMER", ["Reverse proxy TLS : recommandé, non configuré", "Windows Server 2019 / IIS : aucune preuve dépôt", "Sauvegardes/HA/observabilité externe : à confirmer"], AMBER, AMBER_SOFT),
    ]
    for x, title, lines, tone, fill in deploy_cards:
        s.rect(x, 1008, 566, 92, fill, stroke=tone, radius=14)
        s.text(x + 18, 1034, title, 14.5, INK, weight=750)
        for idx, line in enumerate(lines):
            s.circle(x + 20, 1055 + idx * 16, 3.5, tone)
            s.text(x + 31, 1059 + idx * 16, line, 11.5, MUTED, weight=500)

    s.footer("Source : package.json · requirements.txt · FastAPI routers · modèles · Dockerfiles/Compose", "Architecture actuelle — secrets masqués")
    s.save(path)


LOGICAL_MMD = r'''%% MicroCred Goal Flow — architecture logique (source alternative Mermaid)
flowchart LR
  subgraph A[Acteurs et périmètres]
    SA[SUPER_ADMIN / ADMIN / Comité]
    RR[Responsables régionaux Nord / Sud]
    AM[Chef d'agence]
    GP[Gestionnaire de portefeuille]
    SU[SUPPORT]
  end
  subgraph UI[Modules fonctionnels]
    DASH[Dashboard & KPI]
    IMP[Importation MCR]
    USERS[Utilisateurs & GP actifs]
    RES[Restructurés / consolidés / Orpheline]
    PLAN[Planning · visites · ordres de mission]
    OBJ[Objectifs · baisse PAR]
    TAEG[TAEG · simulateur TEG]
    REP[Rapports & exports]
  end
  subgraph S[Services métier]
    AUTH[Identité · RBAC · périmètres]
    IMPORT[Validation · imports · réconciliation]
    KPI[KPI · PAR · risque · objectifs]
    PLANS[Planning · scoring · scheduler · alertes]
    AGENTS[GP actifs · lifecycle · matricules]
    REPORT[Excel · PDF · DOCX]
  end
  subgraph D[Données]
    IDENT[Utilisateurs · agents · agences]
    MCR[Lots · loans_raw · snapshots · metrics]
    PILOT[Objectifs · règles · audits]
    PDATA[Planning · actions · missions]
  end
  A --> UI --> S --> D
  IMP --> IMPORT --> MCR
  DASH --> KPI --> MCR
  PLAN --> PLANS --> PDATA
  USERS --> AGENTS --> IDENT
  REP --> REPORT
'''


TECHNICAL_MMD = r'''%% MicroCred Goal Flow — architecture technique (source alternative Mermaid)
flowchart LR
  U[Navigateur utilisateur]
  subgraph F[Frontend]
    REACT[React 19.2.6]
    VITE[Vite 8.0.12]
    FETCH[Fetch · cookies · refresh]
    CHARTS[Recharts · Lucide]
  end
  subgraph B[Backend FastAPI 0.136.3 / Python 3.12]
    API[API /api/v1 · routers]
    SCHEMA[Pydantic 2.10 · dépendances]
    SERVICES[Services métier]
    ORM[SQLAlchemy 2.0.36 · psycopg]
    JOB[Scheduler Planning · SMTP optionnel]
    FILES[pandas · openpyxl · ReportLab · python-docx]
  end
  subgraph DB[PostgreSQL 16]
    ID[Identités & audits]
    MCR[Imports · loans_raw · daily_metrics]
    PLAN[Planning · missions · alertes]
    ANALYSE[Restructurés · TAEG/TEG · objectifs]
  end
  EXT[Excel entrant / Excel-PDF-DOCX sortant]
  SMTP[SMTP optionnel]
  U -->|HTTP/HTTPS| REACT
  REACT --> FETCH -->|JSON /api/v1| API
  API --> SCHEMA --> SERVICES --> ORM --> DB
  SERVICES --> FILES --> EXT
  JOB -.-> SMTP
'''


def render(svg_path: Path):
    svg_bytes = svg_path.read_bytes()
    svg_doc = pymupdf.open(stream=svg_bytes, filetype="svg")
    pdf_bytes = svg_doc.convert_to_pdf()
    pdf_path = svg_path.with_suffix(".pdf")
    pdf_path.write_bytes(pdf_bytes)
    pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    page = pdf_doc[0]
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2.0, 2.0), alpha=False)
    pix.save(svg_path.with_suffix(".png"))
    return pdf_path, svg_path.with_suffix(".png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    logical = OUT / "architecture_logique.svg"
    technical = OUT / "architecture_technique.svg"
    logical_svg(logical)
    technical_svg(technical)
    (OUT / "architecture_logique.mmd").write_text(LOGICAL_MMD, encoding="utf-8")
    (OUT / "architecture_technique.mmd").write_text(TECHNICAL_MMD, encoding="utf-8")
    render(logical)
    render(technical)
    print("Generated:")
    for path in sorted(OUT.glob("architecture_*.*")):
        if path.name != Path(__file__).name:
            print(f"- {path.name} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
