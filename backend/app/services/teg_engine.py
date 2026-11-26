# -*- coding: utf-8 -*-
"""Moteur TEG — note ACM n°40. Portage à l'identique du simulateur de Compass (index.html : simProp, simulate, irr, tegT24).

Mode « prop » (tableau T24, celui du simulateur) : taux de période = taux annuel ÷ N, intérêts au nombre de jours réels
(taux ÷ 360 × jours), échéance tombant un dimanche reportée au lundi, franchise capital et intérêt sans intérêts facturés.
Mode « equiv » (exemples de la note) : taux de période équivalent (1 + i)^(1/N) − 1, intérêts par période.
Le TEG est celui de la note : flux par période, TEG = (1 + t)^N − 1.
"""
import calendar
import math
from datetime import date, timedelta

FREQ = {"M": (12, 1, "Mensuelle"), "T": (4, 3, "Trimestrielle"), "Q": (3, 4, "Quadrimestrielle"),
        "S": (2, 6, "Semestrielle"), "A": (1, 12, "Annuelle")}

# Secteur ACM « improvement des conditions de vie » : libellé métier complet (valeur interne conservée
# telle quelle dans le référentiel et les correspondances produits), affiché « ACV » dans l'interface.
ACV_SECTOR = "Autres activités pour l'amélioration de condition de vie"
ACV_LABEL = "ACV"

# À VALIDER (métier) : Compass applique le taux d'étude à tous les crédits, ACV compris (l'ACV n'a qu'un plafond de
# 6 000 DT). Le moteur historique met la commission à 0 pour l'ACV. Passer à False pour s'aligner sur Compass.
ACV_ZERO_FEES = True
ACV_CAP = 6000      # plafond de montant ACV (DT)
MAX_AMOUNT = 40000  # plafond général (DT)


def is_acv_sector(sec) -> bool:
    """Le secteur est-il celui des activités d'amélioration des conditions de vie (ACV) ?"""
    s = str(sec or "").strip().casefold()
    return bool(s) and (s == ACV_SECTOR.casefold() or s == ACV_LABEL.casefold())


def sector_label(sec) -> str:
    """Libellé d'affichage d'un secteur ACM : « ACV » au lieu du libellé métier complet."""
    return ACV_LABEL if is_acv_sector(sec) else sec


def fees_for(D, fee_rate, sec=None) -> float:
    """Commission C : 0 DT pour le secteur ACV si ACV_ZERO_FEES (règle à valider), sinon taux d'étude × D.

    Règle appliquée par le moteur, donc garantie même sur un appel direct à POST /teg/simulate.
    """
    if ACV_ZERO_FEES and is_acv_sector(sec):
        return 0
    return r3(D * fee_rate / 100)


def insurance_for(D, internal=True) -> float:
    """Assurance PA : interne = 0,46 % du montant + IRD 10 DT ; externe = 0 (valeurs à confirmer)."""
    return r3(D * 0.0046 + 10) if internal else 0


def check_params(p, sec=None):
    """Contrôles hors calcul : renvoie la liste des anomalies (vide si OK)."""
    errs = []
    if p.get("firstDate") and p.get("disbDate") and d_(p["firstDate"]) <= d_(p["disbDate"]):
        errs.append("La 1re échéance doit être postérieure au déblocage.")
    if p["D"] > MAX_AMOUNT:
        errs.append(f"Montant supérieur au plafond de {MAX_AMOUNT} DT.")
    if is_acv_sector(sec) and p["D"] > ACV_CAP:
        errs.append(f"Montant ACV supérieur au plafond de {ACV_CAP} DT.")
    return errs


def jround(x):
    """Math.round de JavaScript : au plus proche, demi vers +∞."""
    f = math.floor(x)
    return f + 1 if x - f >= 0.5 else f


def r3(x):
    return jround(x * 1000) / 1000


def d_(s):
    return date.fromisoformat(s)


def add_days(s, n):
    return (d_(s) + timedelta(days=n)).isoformat()


def add_months(s, n):
    d = d_(s)
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1])).isoformat()


def days_between(a, b):
    return (d_(b) - d_(a)).days


def bus_day(s):
    return add_days(s, 1) if d_(s).weekday() == 6 else s


def npv(t, fl):
    return sum(f / (1 + t) ** p for p, f in enumerate(fl))


def irr(fl):
    lo, hi = -0.5, 2.0
    flo, fhi = npv(lo, fl), npv(hi, fl)
    if not flo * fhi < 0:
        return math.nan
    for _ in range(300):
        mid = (lo + hi) / 2
        f = npv(mid, fl)
        if abs(f) < 1e-11:
            return mid
        if (f > 0) == (flo > 0):
            lo, flo = mid, f
        else:
            hi = mid
    return (lo + hi) / 2


def annuity(P, i, n):
    return P / n if i == 0 else P * i / (1 - (1 + i) ** -n)


def _flows(T, extra, I, f0, inst):
    if T == 1:
        return [f0, I, *inst] if extra else [f0 + I, *inst]
    return [f0, 0, *inst] if extra else [f0, *inst]


def _common(p):
    N, fm, _ = FREQ[p.get("freq", "M")]
    D, C, PA = p["D"], p.get("fees") or 0, p.get("ins") or 0
    n = max(1, jround(p["n"]))
    g = min(max(0, jround(p.get("grace") or 0)), n - 1)
    first = p.get("firstDate") or add_months(p["disbDate"], fm)
    # firstDatePrinted : la date saisie est celle imprimée par T24 (déjà reportée du dimanche au lundi).
    # On retrouve alors la date contractuelle : un lundi imprimé = dimanche contractuel (la veille).
    if p.get("firstDate") and p.get("firstDatePrinted") and d_(first).weekday() == 0:
        first = add_days(first, -1)
    prev_start = add_months(first, -fm)
    gap = days_between(p["disbDate"], prev_start) if p.get("firstDate") else 0
    NJ = gap + 1 if gap > 0 else 0
    return N, fm, D, C, PA, n, g, first, prev_start, gap, NJ


def _pick_constant_installment(sched, a_star, m):
    """Règle T24 de l'échéance constante.

    a_star est l'échéance exacte (réelle) trouvée par dichotomie. Des deux millimes qui l'encadrent, on garde celui
    pour lequel la dernière échéance (solde) s'écarte le moins de l'échéance constante. À égalité, le millime inférieur.
    Renvoie (échéancier, échéance retenue).
    """
    a_bas = math.floor(a_star * 1000 + 1e-9) / 1000
    best = None
    for c in (r3(a_bas), r3(a_bas + 0.001)):
        sch = sched(c)
        ecart = abs(sch[m - 1]["pay"] - c)
        if best is None or ecart < best[0] - 1e-12:
            best = (ecart, sch, c)
    return best[1], best[2]


def sim_prop(p):
    N, fm, D, C, PA, n, g, first, prev_start, gap, NJ = _common(p)
    rate, inter = p["rate"], p.get("inter") or 0
    i, iq = rate / N, rate / 360
    I = r3(iq * D * NJ) if NJ > 0 and inter else 0
    T = inter if NJ > 0 else 0
    extra = NJ >= 15
    dt = [bus_day(add_months(first, fm * k)) for k in range(n)]
    K = D + I if T == 2 else D
    prev, def_int, k = (prev_start if gap > 0 else p["disbDate"]), 0.0, 1
    rows = []

    def d_int(c, a, b):
        return r3(c * iq * days_between(a, b))

    if T == 1:
        rows.append({"k": 0, "label": "Intérêts intercalaires (a0)", "date": add_days(prev_start, 1), "cap0": D, "pay": I, "int": I, "prin": 0, "cap1": D})
    prin_share = K / n  # quote-part fixée UNE fois sur le capital initial K0
    gt = p.get("graceType", "cap")
    for j in range(g):
        dte, it = dt[j], d_int(K, prev, dt[j])
        if gt == "int":
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": it, "int": it, "prin": 0, "cap1": r3(K), "label": "Franchise capital (intérêts payés)"})
        elif gt == "prin":
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": r3(prin_share), "int": 0, "prin": r3(prin_share), "cap1": r3(K - prin_share), "label": "Franchise intérêt (intérêts reportés)"})
            def_int += it
            K -= prin_share
        else:
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": 0, "int": 0, "prin": 0, "cap1": r3(K), "label": "Franchise capital et intérêt (sans intérêts)"})
        prev = dte
        k += 1
    m = n - g

    def sched(a):
        out, cap, pv = [], r3(K), prev
        for j in range(m):
            it = d_int(cap, pv, dt[g + j]) + r3(def_int / m)
            if T == 3 and j == 0:
                it += I * (1 + i)
            last = j == m - 1
            pay = cap + it if last else a
            prin = pay - it
            out.append({"date": dt[g + j], "cap0": r3(cap), "pay": r3(pay), "int": r3(it), "prin": r3(prin), "cap1": 0 if last else r3(cap - prin)})
            cap, pv = r3(cap - prin), dt[g + j]
        return out

    # Crédit flexible (T24) : intérêts seuls, capital en deux fois (échéance n ÷ 2 et dernière), 1re part fixée pour que
    # les deux grosses échéances soient égales ; in fine : tout le capital à la dernière échéance.
    ltype = p.get("ltype", "amort")
    fx = ltype in ("flex", "infine")
    b = n if ltype == "infine" else max(g + 1, n // 2)

    def flex(P1):
        out, cap, pv = [], r3(K), prev
        for j in range(g, n):
            it = d_int(cap, pv, dt[j]) + r3(def_int / m)
            if T == 3 and j == g:
                it += I * (1 + i)
            prin = cap if j == n - 1 else P1 if j == b - 1 else 0
            out.append({"date": dt[j], "cap0": r3(cap), "pay": r3(prin + it), "int": r3(it), "prin": r3(prin), "cap1": r3(cap - prin),
                        "label": "1re part du capital" if prin and j < n - 1 else ""})
            cap, pv = r3(cap - prin), dt[j]
        return out

    lo, hi, P1 = 0.0, (K if fx else K * 2), 0
    if fx:
        if b < n:
            for _ in range(80):
                mid = (lo + hi) / 2
                o = flex(mid)
                if o[b - 1 - g]["pay"] < o[m - 1]["pay"]:
                    lo = mid
                else:
                    hi = mid
        P1 = r3(hi) if b < n else 0
        sch = flex(P1)
    else:  # échéance constante : la dernière égale les autres, au millime près
        for _ in range(80):
            mid = (lo + hi) / 2
            if sched(mid)[m - 1]["pay"] > mid:
                lo = mid
            else:
                hi = mid
        sch, a = _pick_constant_installment(sched, hi, m)
    if fx:
        a = sch[m - 1]["pay"]
    for r in sch:
        rows.append({"k": k, **r})
        k += 1
    f0 = -(D - C - PA)
    flows = _flows(T, extra, I, f0, [r["pay"] for r in rows if r["k"] > 0])
    t = irr(flows)
    total_paid, total_int = sum(r["pay"] for r in rows), sum(r["int"] for r in rows)
    return {"i": i, "a": a, "flex": ltype == "flex", "infine": ltype == "infine", "P1": P1, "b": b, "n": n, "g": g, "NJ": NJ, "I": I, "T": T,
            "extra": extra, "rows": rows, "flows": flows, "t": t, "teg": (1 + t) ** N - 1, "N": N, "first": first,
            "totalPaid": total_paid, "totalInt": total_int, "cost": total_paid + C + PA - D, "net": D - C - PA}


def sim_equiv(p):
    """Taux de période équivalent : reproduit les exemples chiffrés de la note ACM n°40."""
    N, fm, D, C, PA, n, g, first, prev_start, gap, NJ = _common(p)
    rate, inter = p["rate"], p.get("inter") or 0
    i, iq = (1 + rate) ** (1 / N) - 1, (1 + rate) ** (1 / 360) - 1
    I = r3(iq * D * NJ) if NJ > 0 and inter else 0
    T = inter if NJ > 0 else 0
    extra = NJ >= 15
    K = D + I if T == 2 else D
    rows = []
    if T == 1:
        rows.append({"k": 0, "label": "Intérêts intercalaires (a0)", "date": add_days(prev_start, 1), "cap0": D, "pay": I, "int": I, "prin": 0, "cap1": D})
    k, cap_int, def_int = 1, 0.0, 0.0
    prin_share = K / n
    gt = p.get("graceType", "cap")
    for _ in range(g):
        it, dte = K * i, add_months(first, fm * (k - 1))
        if gt == "int":
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": r3(it), "int": r3(it), "prin": 0, "cap1": r3(K), "label": "Franchise capital (intérêts payés)"})
        elif gt == "prin":
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": r3(prin_share), "int": 0, "prin": r3(prin_share), "cap1": r3(K - prin_share), "label": "Franchise intérêt (intérêts reportés)"})
            def_int += it
            K -= prin_share
        else:
            rows.append({"k": k, "date": dte, "cap0": r3(K), "pay": 0, "int": 0, "prin": 0, "cap1": r3(K + it), "label": "Franchise capital et intérêt (capitalisés)"})
            K += it
            cap_int += it
        k += 1
    m = n - g
    a = r3(annuity(K, i, m) + def_int / m)
    cap = K
    for j in range(m):
        it = cap * i + def_int / m
        if T == 3 and j == 0:
            it += I * (1 + i)
        last = j == m - 1
        pay = cap + it if last else a
        prin = pay - it
        rows.append({"k": k, "date": add_months(first, fm * (k - 1)), "cap0": r3(cap), "pay": r3(pay), "int": r3(it), "prin": r3(prin), "cap1": 0 if last else r3(cap - prin)})
        cap -= prin
        k += 1
    flows = _flows(T, extra, I, -(D - C - PA), [r["pay"] for r in rows if r["k"] > 0])
    t = irr(flows)
    total_paid = sum(r["pay"] for r in rows)
    return {"i": i, "a": a, "n": n, "g": g, "NJ": NJ, "I": I, "T": T, "extra": extra, "rows": rows, "flows": flows, "t": t,
            "teg": (1 + t) ** N - 1, "N": N, "first": first, "totalPaid": total_paid, "totalInt": sum(r["int"] for r in rows) + cap_int,
            "cost": total_paid + C + PA - D, "net": D - C - PA}


def indicateur_base365(r, disb_date):
    """Indicateur actuariel base 365 (Σ échéance ÷ (1 + x)^(jours ÷ 365) = net versé).

    ATTENTION : ce n'est PAS le TEG imprimé par T24 (qui est le TEG de la note ACM n°40 : r["teg"]). Indicateur interne,
    sans valeur réglementaire : ne pas afficher comme TEG.
    """
    fl = [(days_between(disb_date, x["date"]) / 365, x["pay"]) for x in r["rows"] if x["pay"] > 0]

    def f(y):
        return sum(v / (1 + y) ** t for t, v in fl) - r["net"]

    if not fl or not r["net"] > 0 or f(0) < 0:
        return math.nan
    lo, hi = 0.0, 5.0
    for _ in range(200):
        m = (lo + hi) / 2
        if f(m) > 0:
            lo = m
        else:
            hi = m
    return (lo + hi) / 2


teg_t24 = indicateur_base365  # alias de compatibilité (ancien nom trompeur)