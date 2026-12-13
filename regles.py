"""Critères des stratégies NCAAB / NCAAW (cours de L'École des Paris).

Chaque fonction reçoit un état de match (dict) et retourne None ou une alerte :
    {"cle": str, "titre": str, "criteres": [(texte, True/False/None)], "ligne": str}
None = la stratégie ne s'applique pas à ce moment (hors fenêtre de temps).
Un critère à None = donnée manquante, affiché « à vérifier ».

État de match attendu :
    ligue      "ncaab" ou "ncaaw"
    id         identifiant du match
    periode    numéro de période (NCAAB : 1-2 demies, NCAAW : 1-4 quarts, plus = prolongation)
    sec        secondes restantes dans la période
    equipes    [A, B] avec pour chacune :
        nom, score, pts_per (points dans la période en cours),
        fautes_per (fautes d'équipe dans la période en cours, ou None),
        lf_pct (% au lancer franc dans le match, ou None), lf_tentes
    possession nom de l'équipe qui a le ballon, ou None
"""

# Seuils (modifiables). Ceux marqués « choix » ne sont pas chiffrés dans le cours.
S = {
    "lf_min": 75,            # cours
    "lf_tentes_min": 6,      # choix : sous 6 lancers tentés, le % n'est pas fiable
    "momentum_comeback": 8,  # cours (domination 8+)
    "under_serre": 5,        # choix : « écart serré en 2e demie » = 5 points ou moins
    "ncaaw_momentum_max": 6, # cours : « 7 points = no good »
    "avance": 30,            # retard d'ESPN à compenser quand le chrono tourne, en secondes
}

# Toutes les fenêtres sont en temps RÉEL du match : le retard d'ESPN est compensé par S["avance"],
# seulement quand le chrono tourne (s'il est arrêté, le temps d'ESPN est déjà le bon).
# Team Total : Bet365 ferme ces lignes à 4:00, donc fenêtre de 5:00 à 4:05.
TT_FENETRE = (245, 300)   # secondes restantes
TT_PRE = (301, 420)       # pré-alerte de 7:00 à 5:01

FENETRES = {4: (225, 270), 3: (165, 195), 2: (105, 135)}  # secondes restantes


def _fenetre(sec):
    for m, (lo, hi) in FENETRES.items():
        if lo <= sec <= hi:
            return m
    return None


def _meneur(g):
    a, b = g["equipes"]
    return (a, b) if a["score"] >= b["score"] else (b, a)


def _lf_ok(t):
    if t.get("lf_pct") is None or (t.get("lf_tentes") or 0) < S["lf_tentes_min"]:
        return None
    return t["lf_pct"] >= S["lf_min"]


def _ge(x, n):
    return None if x is None else x >= n


def _lt(x, n):
    return None if x is None else x < n


def _alerte(g, code, titre, crit, ligne, fen="", bonus=None):
    return {"cle": f"{g['ligue']}-{g['id']}-{code}-{fen}", "titre": titre, "criteres": crit, "ligne": ligne,
            "bonus": bonus or []}


def _pct(t, n):
    return t.get("lf_pct") is not None and (t.get("lf_tentes") or 0) >= S["lf_tentes_min"] and t["lf_pct"] >= n


def confiance(a):
    """1 à 5 étoiles. Tous les critères cochés = 3. +1 par atout (max 5), -1 par critère à vérifier (min 1)."""
    inconnus = sum(1 for _, ok in a["criteres"] if ok is None)
    atouts = sum(1 for _, ok in a.get("bonus", []) if ok)
    return max(1, min(5, 3 + atouts - inconnus))


# ---------------- NCAAB masculin (2e demie = période 2) ----------------

def ncaab_tt_over(g):
    if g["periode"] != 2 or not (TT_FENETRE[0] <= g["sec"] <= TT_FENETRE[1]):
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom_adv = t["pts_per"] - m["pts_per"]
    crit = [
        (f"Écart {ecart} (4 à 10)", 4 <= ecart <= 10),
        (f"{m['nom']} en bonus ({t['fautes_per'] if t['fautes_per'] is not None else '?'} fautes adverses en 2e demie, 7+)", _ge(t["fautes_per"], 7)),
        (f"{m['nom']} : {m['pts_per']} pts en 2e demie (30+)", m["pts_per"] >= 30),
        (f"Pas de comeback adverse (momentum {t['nom']} {mom_adv:+d}, sous +{S['momentum_comeback']})", mom_adv < S["momentum_comeback"]),
        (f"LF {m['nom']} {_fmt_pct(m)} (75 %+)", _lf_ok(m)),
    ]
    ligne = f"{m['nom']} TT over entre {m['score'] + 7.5} et {m['score'] + 10.5} (il faut 8 à 11 pts) · VITE : lignes fermées à 4:00"
    bonus = [
        (f"Double bonus : {t['fautes_per']} fautes adverses (10+, 2 lancers à chaque faute)", _ge(t["fautes_per"], 10)),
        (f"{m['nom']} très chaud : {m['pts_per']} pts en 2e demie (35+)", m["pts_per"] >= 35),
        (f"Très bon aux LF : {_fmt_pct(m)} (80 %+)", _pct(m, 80)),
    ]
    return _alerte(g, "tt", "Team Total Over", crit, ligne, bonus=bonus)


def ncaab_gt_over(g):
    fen = _fenetre(g["sec"])
    if g["periode"] != 2 or fen is None:
        return None
    m, t = _meneur(g)
    a, b = g["equipes"]
    ecart = m["score"] - t["score"]
    total = a["score"] + b["score"]
    cible = {4: (18, 22), 3: (14, 16), 2: (10, 12)}[fen]
    mom_adv = t["pts_per"] - m["pts_per"]
    crit = [
        (f"Écart {ecart} (4 à 10)", 4 <= ecart <= 10),
        (f"{m['nom']} en bonus (7+ fautes adverses en 2e demie)", _ge(t["fautes_per"], 7)),
        (f"Les deux à 30+ pts en 2e demie ({a['pts_per']} et {b['pts_per']})", a["pts_per"] >= 30 and b["pts_per"] >= 30) if fen == 4 else (f"Points en 2e demie : {a['pts_per']} et {b['pts_per']}", True),
        (f"Pas de comeback (momentum {t['nom']} {mom_adv:+d})", mom_adv < S["momentum_comeback"]),
    ]
    both = _ge(m["fautes_per"], 7)
    extra = " · les deux en bonus = plus de value" if (both and _ge(t["fautes_per"], 7)) else ""
    ligne = f"Game total over entre {total + cible[0] - 0.5} et {total + cible[1] - 0.5} (il faut {cible[0]} à {cible[1]} pts à {fen} min){extra}"
    bonus = [
        ("Les deux équipes en bonus (cours : plus de value)", bool(both and _ge(t["fautes_per"], 7))),
        ("Double bonus d'un côté (10+ fautes)", bool(_ge(t["fautes_per"], 10) or _ge(m["fautes_per"], 10))),
        (f"Match qui score : les deux à 35+ en 2e demie ({a['pts_per']} et {b['pts_per']})", a["pts_per"] >= 35 and b["pts_per"] >= 35),
    ]
    return _alerte(g, "gto", f"Game Total Over · {fen} min", crit, ligne, fen, bonus)


def ncaab_gt_under(g):
    fen = _fenetre(g["sec"])
    if g["periode"] != 2 or fen is None:
        return None
    m, t = _meneur(g)
    a, b = g["equipes"]
    ecart = m["score"] - t["score"]
    total = a["score"] + b["score"]
    couvre = {4: 18, 3: 15, 2: 11}[fen]
    diff_per = abs(a["pts_per"] - b["pts_per"])
    crit = [
        (f"Écart {ecart} (0 à 3 premium, ou 12+ blowout)", ecart <= 3 or ecart >= 12),
        (f"Personne en bonus (moins de 6 fautes chacune : {a['fautes_per']} et {b['fautes_per']})", None if None in (a["fautes_per"], b["fautes_per"]) else (a["fautes_per"] < 6 and b["fautes_per"] < 6)),
        (f"2e demie serrée (écart de {diff_per}, {S['under_serre']} ou moins)", diff_per <= S["under_serre"]),
    ]
    if fen == 4:
        crit.append((f"Les deux sous 24 pts en 2e demie ({a['pts_per']} et {b['pts_per']})", a["pts_per"] < 24 and b["pts_per"] < 24))
    ligne = f"Game total under {total + couvre + 0.5} ou plus (la ligne doit couvrir {couvre}+ pts) · vérifier le pace du shot clock"
    bonus = [
        (f"Écart premium de 0 à 3 (cours) : {ecart}", ecart <= 3),
        (f"Très peu de fautes (3 ou moins chacune : {a['fautes_per']} et {b['fautes_per']})", None not in (a["fautes_per"], b["fautes_per"]) and a["fautes_per"] <= 3 and b["fautes_per"] <= 3),
        (f"Match lent : les deux sous 20 pts en 2e demie ({a['pts_per']} et {b['pts_per']})", a["pts_per"] < 20 and b["pts_per"] < 20),
    ]
    return _alerte(g, "gtu", f"Game Total Under · {fen} min", crit, ligne, fen, bonus)


def ncaab_spread_hack(g):
    if g["periode"] != 2 or not (120 <= g["sec"] <= 240):
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom = m["pts_per"] - t["pts_per"]
    poss = g.get("possession")
    crit = [
        (f"Écart {ecart} (4 à 10)", 4 <= ecart <= 10),
        (f"{m['nom']} domine la 2e demie ({mom:+d}, 8+)", mom >= S["momentum_comeback"]),
        (f"LF {m['nom']} {_fmt_pct(m)} (75 %+)", _lf_ok(m)),
        (f"Ballon à {m['nom']}" if poss else "Possession inconnue (idéalement ballon à l'équipe qui mène)", None if not poss else poss == m["nom"]),
    ]
    ligne = f"{m['nom']} handicap entre -2.5 et -6.5"
    bonus = [
        (f"Domination forte : {mom:+d} en 2e demie (12+)", mom >= 12),
        (f"Très bon aux LF : {_fmt_pct(m)} (80 %+)", _pct(m, 80)),
        (f"Écart confortable de 6 à 10 : {ecart}", 6 <= ecart <= 10),
    ]
    return _alerte(g, "hack", "Spread Hack", crit, ligne, bonus=bonus)


def ncaab_ml_comeback(g):
    if g["periode"] != 2 or g["sec"] < 120:
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom = t["pts_per"] - m["pts_per"]
    if mom < S["momentum_comeback"]:
        return None  # pas de domination : rien à surveiller
    crit = [
        (f"{t['nom']} domine la 2e demie ({mom:+d}, 8+)", True),
        (f"Écart {ecart} (0 à 10)", ecart <= 10),
    ]
    if ecart <= 3:
        ligne, code = f"{t['nom']} moneyline à 2.5+", "ml"
    else:
        ligne, code = f"{t['nom']} handicap +6.5 ou plus (sinon attendre un déficit de 0 à 3 pour la moneyline)", "sp"
    bonus = [
        (f"Domination forte : {mom:+d} en 2e demie (12+)", mom >= 12),
        (f"Beaucoup de temps pour finir le comeback ({g['sec'] // 60} min, 6+)", g["sec"] >= 360),
        (f"Déficit de 0 à 3 : moneyline (cours)", ecart <= 3),
    ]
    return _alerte(g, "cb" + code, "Moneyline / Spread comeback", crit, ligne, bonus=bonus)


# ---------------- NCAAW féminin (4e quart = période 4) ----------------

def ncaaw_tt_over(g):
    if g["periode"] != 4 or not (TT_FENETRE[0] <= g["sec"] <= TT_FENETRE[1]):
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom = abs(m["pts_per"] - t["pts_per"])
    crit = [
        (f"Écart {ecart} (4 à 10, premium 5 à 8)", 4 <= ecart <= 10),
        (f"{m['nom']} en bonus (5+ fautes adverses dans le quart)", _ge(t["fautes_per"], 5)),
        (f"{m['nom']} : {m['pts_per']} pts au 4e (10+)", m["pts_per"] >= 10),
        (f"Momentum du 4e égal (écart de {mom}, 7 = no good)", mom <= S["ncaaw_momentum_max"]),
        (f"LF {m['nom']} {_fmt_pct(m)} (75 %+)", _lf_ok(m)),
    ]
    ligne = f"{m['nom']} TT over entre {m['score'] + 5.5} et {m['score'] + 7.5} (il faut 6 à 8 pts) · VITE : lignes fermées à 4:00"
    bonus = [
        (f"Écart premium de 5 à 8 (cours) : {ecart}", 5 <= ecart <= 8),
        (f"{m['nom']} très chaude : {m['pts_per']} pts au 4e (14+)", m["pts_per"] >= 14),
        (f"Très bonne aux LF : {_fmt_pct(m)} (80 %+)", _pct(m, 80)),
    ]
    return _alerte(g, "wtt", "Team Total Over 4e quart", crit, ligne, bonus=bonus)


def ncaaw_gt_over(g):
    fen = _fenetre(g["sec"])
    if g["periode"] != 4 or fen is None:
        return None
    m, t = _meneur(g)
    a, b = g["equipes"]
    ecart = m["score"] - t["score"]
    total = a["score"] + b["score"]
    cible = {4: (15, 17), 3: (12, 14), 2: (8, 10)}[fen]
    mom_adv = t["pts_per"] - m["pts_per"]
    crit = [
        (f"Écart {ecart} (4 à 10, premium 5 à 8)", 4 <= ecart <= 10),
        (f"{m['nom']} en bonus (5+ fautes adverses dans le quart)", _ge(t["fautes_per"], 5)),
        (f"Les deux à 12+ pts au 4e ({a['pts_per']} et {b['pts_per']})", a["pts_per"] >= 12 and b["pts_per"] >= 12),
        (f"Pas de comeback (momentum {t['nom']} {mom_adv:+d})", mom_adv < 7),
    ]
    ligne = f"Game total over entre {total + cible[0] - 0.5} et {total + cible[1] - 0.5} (il faut {cible[0]} à {cible[1]} pts) · reload seulement si la ligne monte"
    bonus = [
        (f"Écart premium de 5 à 8 (cours) : {ecart}", 5 <= ecart <= 8),
        ("Les deux équipes en bonus (5+ fautes chacune)", bool(_ge(t["fautes_per"], 5) and _ge(m["fautes_per"], 5))),
        (f"Match qui score : les deux à 15+ au 4e ({a['pts_per']} et {b['pts_per']})", a["pts_per"] >= 15 and b["pts_per"] >= 15),
    ]
    return _alerte(g, "wgto", f"Game Total Over · {fen} min", crit, ligne, fen, bonus)


# ---------------- Pré-alertes : 1 à 2 min avant la fenêtre, pour ouvrir Bet365 à l'avance ----------------

def ncaab_tt_pre(g):
    if g["periode"] != 2 or not (TT_PRE[0] <= g["sec"] <= TT_PRE[1]):
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom_adv = t["pts_per"] - m["pts_per"]
    crit = [
        (f"Écart {ecart} (4 à 10 visé)", 3 <= ecart <= 11),
        (f"{t['fautes_per'] if t['fautes_per'] is not None else '?'} fautes adverses en 2e demie (bonus à 7)", _ge(t["fautes_per"], 5)),
        (f"{m['nom']} : {m['pts_per']} pts en 2e demie (30 visé)", m["pts_per"] >= 24),
        (f"Pas de comeback adverse (momentum {t['nom']} {mom_adv:+d})", mom_adv < S["momentum_comeback"]),
        (f"LF {m['nom']} {_fmt_pct(m)} (75 %+)", _lf_ok(m)),
    ]
    ligne = f"Ouvre {m['nom']} Team Total dans Bet365 : la fenêtre ouvre à 5:00 (lignes fermées à 4:00)"
    a = _alerte(g, "ttpre", "Pré-alerte Team Total Over", crit, ligne)
    a["pre"] = True
    return a


def ncaaw_tt_pre(g):
    if g["periode"] != 4 or not (TT_PRE[0] <= g["sec"] <= TT_PRE[1]):
        return None
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    mom = abs(m["pts_per"] - t["pts_per"])
    crit = [
        (f"Écart {ecart} (4 à 10 visé)", 3 <= ecart <= 11),
        (f"{t['fautes_per'] if t['fautes_per'] is not None else '?'} fautes adverses dans le quart (bonus à 5)", _ge(t["fautes_per"], 3)),
        (f"{m['nom']} : {m['pts_per']} pts au 4e (10 visé)", m["pts_per"] >= 7),
        (f"Momentum du 4e égal (écart de {mom})", mom <= S["ncaaw_momentum_max"]),
        (f"LF {m['nom']} {_fmt_pct(m)} (75 %+)", _lf_ok(m)),
    ]
    ligne = f"Ouvre {m['nom']} Team Total dans Bet365 : la fenêtre ouvre à 5:00 (lignes fermées à 4:00)"
    a = _alerte(g, "wttpre", "Pré-alerte Team Total Over 4e quart", crit, ligne)
    a["pre"] = True
    return a


def _fmt_pct(t):
    if t.get("lf_pct") is None:
        return "n/d"
    return f"{t['lf_pct']:.0f} % ({t.get('lf_tentes', 0)} tentés)"


REGLES = {
    "ncaab": [ncaab_tt_pre, ncaab_tt_over, ncaab_gt_over, ncaab_gt_under, ncaab_spread_hack, ncaab_ml_comeback],
    "ncaaw": [ncaaw_tt_pre, ncaaw_tt_over, ncaaw_gt_over],
}


def temps_reel(g):
    """Copie de l'état avec le temps estimé du vrai match.
    Chrono qui tourne : ESPN est en retard, on retranche S["avance"].
    Chrono arrêté (même temps qu'à la lecture précédente) : on garde le temps d'ESPN."""
    g2 = dict(g)
    g2["sec_espn"] = g["sec"]
    g2["sec"] = g["sec"] if g.get("horloge_arretee") else max(0, g["sec"] - S["avance"])
    return g2


def evaluer(g):
    """Retourne les alertes dont aucun critère n'est faux (les inconnus sont tolérés)."""
    out = []
    if "sec_espn" not in g:
        g = temps_reel(g)
    for f in REGLES[g["ligue"]]:
        a = f(g)
        if a and all(ok is not False for _, ok in a["criteres"]):
            out.append(a)
    return out


def tableau(g):
    """Fautes, points et % LF de chaque équipe (2e demie chez les gars, quart en cours chez les filles)."""
    per = "2e demie" if g["ligue"] == "ncaab" else f"{g['periode']}e quart"
    out = [f"📊 {per} :"]
    for t in g["equipes"]:
        f = "?" if t.get("fautes_per") is None else t["fautes_per"]
        lf = "n/d" if t.get("lf_pct") is None else f"{t['lf_pct']:.0f} % ({t.get('lf_tentes', 0)} tentés, match)"
        out.append(f"• {t['nom']} : {t['pts_per']} pts · {f} fautes · LF {lf}")
    return out


def message(g, a):
    if "sec_espn" not in g:
        g = temps_reel(g)
    a_, b_ = g["equipes"]
    mm, ss = divmod(int(g["sec"]), 60)
    em, es = divmod(int(g["sec_espn"]), 60)
    per = ("2e demie" if g["periode"] == 2 else f"période {g['periode']}") if g["ligue"] == "ncaab" else f"{g['periode']}e quart"
    lignes = [f"{'🟡' if a.get('pre') else '🏀'} {a['titre']} ({g['ligue'].upper()})",
              f"{a_['nom']} {a_['score']} – {b_['score']} {b_['nom']} · ≈{mm}:{ss:02d} en vrai · {per}"
              + (f" ({g.get('source', 'source')} {em}:{es:02d}" + (", chrono arrêté" if g.get("horloge_arretee") else "") + ")" if S["avance"] else "")]
    if not a.get("pre"):
        n = confiance(a)
        lignes.insert(1, f"Confiance : {'⭐' * n}{'☆' * (5 - n)} ({n}/5)")
    lignes.extend(tableau(g))
    for txt, ok in a["criteres"]:
        lignes.append(("✅ " if ok else "⚠️ à vérifier : ") + txt)
    if not a.get("pre"):
        for txt, ok in a.get("bonus", []):
            if ok:
                lignes.append("⭐ " + txt)
    lignes.append("→ " + a["ligne"])
    lignes.append("Pas encore le moment de miser : attends l'alerte 🏀." if a.get("pre") else "Vérifie la ligne dans Bet365 avant de miser.")
    return "\n".join(lignes)
