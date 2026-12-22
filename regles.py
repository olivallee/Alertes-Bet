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
    "ncaab_fautes_min": 10,  # NCAAB : alerte seulement si les DEUX équipes ont 10+ fautes (double bonus). 0 = désactivé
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
            "bonus": bonus or [], "code": code, "fen": str(fen)}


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
        (f"Les deux à 30+ pts en 2e demie ({a['pts_per']} et {b['pts_per']})", a["pts_per"] >= 30 and b["pts_per"] >= 30),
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


# ---------------- NFL (cours du 18 août 2026) ----------------
# État NFL : equipes [A, B] avec nom (abréviation), score, pts_q (points dans le quart en cours),
#   pts_q1 (points au 1er quart), fg (field goals réussis dans le match, ou None), fg_1h (en 1re demie, ou None),
#   timeouts ; possession (nom de l'équipe qui a le ballon, ou None) ; yds_td (verges jusqu'aux buts adverses
#   pour l'équipe qui a le ballon, ou None) ; essai, distance, zone_rouge.

ECARTS_FG = {0, 1, 2, 3, 4, 5, 6, 9, 10, 11}   # écarts où les deux équipes prennent le FG (cours)


def _nfl_equipes(g):
    a, b = g["equipes"]
    poss = g.get("possession")
    avec = next((t for t in g["equipes"] if t["nom"] == poss), None)
    sans = next((t for t in g["equipes"] if t["nom"] != poss), None) if avec else None
    return a, b, avec, sans


def _pos(g):
    """Texte de position : « sa 25 » / « la 40 adverse » / « le milieu »."""
    y = g.get("yds_td")
    if y is None:
        return "position inconnue"
    if y == 50:
        return "au milieu (50)"
    return f"sa {100 - y}" if y > 50 else f"la {y} adverse"


def _e(n):
    return f"{n}er" if n == 1 else f"{n}e"


def _entre(y, lo, hi):
    return None if y is None else lo <= y <= hi


def nfl_fg_1h(g):
    if g["periode"] != 2 or not (225 <= g["sec"] <= 270):
        return None
    a, b, _, _ = _nfl_equipes(g)
    ecart = abs(a["score"] - b["score"])
    fg = None if a.get("fg") is None or b.get("fg") is None else a["fg"] + b["fg"]
    fg1 = None if a.get("fg_1h") is None or b.get("fg_1h") is None else a["fg_1h"] + b["fg_1h"]
    crit = [
        (f"Le match a déjà des field goals ({'?' if fg is None else fg})", None if fg is None else fg >= 1),
        (f"Écart {ecart} : les deux prendraient le FG (0-6 ou 9-11)", ecart in ECARTS_FG),
    ]
    bonus = [
        ("Les deux équipes ont déjà réussi un FG", bool(a.get("fg") and b.get("fg"))),
        (f"Match serré : écart {ecart} (0 à 3)", ecart <= 3),
        (f"Déjà {fg} FG dans le match (2+)", bool(fg and fg >= 2)),
    ]
    n = "X" if fg1 is None else f"{fg1 + 0.5}"
    ligne = f"1st half over {n} field goals (gagne avec 1 FG), cote 2.5+ · vérifie que les deux kickers sont bons"
    return _alerte(g, "fg1h", "Over field goal 1st half", crit, ligne, bonus=bonus)


def nfl_tt_1h(g):
    if g["periode"] != 2 or not (120 <= g["sec"] <= 600):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    # l'équipe visée : celle qui a le ballon, ou l'autre si celle-ci est dans la red zone (elle aura le ballon bientôt)
    cible, autre = (sans, avec) if g.get("zone_rouge") and sans["pts_q1"] >= 7 and avec["pts_q1"] < 7 else (avec, sans)
    ecart = cible["score"] - autre["score"]
    crit = [
        (f"Bonne game offensive au 1er quart : {cible['nom']} {cible['pts_q1']} pts (7+)", cible["pts_q1"] >= 7),
        (f"{cible['nom']} a le ballon" if cible is avec else f"{autre['nom']} dans la red zone : {cible['nom']} aura le ballon bientôt", True),
        (f"Écart {ecart:+d} : {cible['nom']} prendrait le FG", ecart >= -10),
    ]
    bonus = [
        (f"Offensive en feu : {cible['pts_q1']} pts au 1er quart (10+)", cible["pts_q1"] >= 10),
        (f"Déjà proche du FG range ({_pos(g)})", cible is avec and _entre(g.get("yds_td"), 0, 50) is True),
        (f"{cible['nom']} a déjà réussi un FG (kicker en confiance)", bool(cible.get("fg"))),
    ]
    ligne = f"{cible['nom']} 1st half team total over {cible['score'] + 2.5} (gagne avec 1 FG) · vérifie le kicker"
    return _alerte(g, f"tt1h{cible['nom']}", "TT over 1st half", crit, ligne, bonus=bonus)


def nfl_under_quart(g):
    if g["periode"] not in (1, 3) or not (210 <= g["sec"] <= 270):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    y = g.get("yds_td")
    zone = None if y is None else (True if y >= 70 else (None if y >= 60 else False))
    crit = [
        (f"{avec['nom']} dans sa 30 ({_pos(g)}) · entre sa 30 et sa 40 = zone grise", zone),
    ]
    bonus = [
        (f"{avec['nom']} mène le match (tempo)", avec["score"] > sans["score"]),
        (f"Encore plus loin : {_pos(g)} (sa 20 et moins)", _entre(y, 80, 100) is True),
        ("1er essai : il reste tout un drive à jouer", g.get("essai") == 1),
    ]
    ligne = f"Under du {_e(g['periode'])} quart / no next points, cote 1.7+ · plus de value si {avec['nom']} court beaucoup"
    return _alerte(g, "underq", f"Under {_e(g['periode'])} quart", crit, ligne, f"q{g['periode']}", bonus)


def nfl_spread_quart(g):
    if g["periode"] not in (1, 3) or not (270 <= g["sec"] <= 330):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    y = g.get("yds_td")
    ecart = avec["score"] - sans["score"]
    crit = [
        (f"{avec['nom']} entre le milieu et la 40 adverse ({_pos(g)})", _entre(y, 40, 50)),
        (f"Bonne game offensive : {avec['nom']} {avec['score']} pts (7+)", avec["score"] >= 7),
        (f"Écart {ecart:+d} : {avec['nom']} prendrait le FG", ecart >= -10),
    ]
    bonus = [
        (f"Offensive en feu : {avec['score']} pts (14+)", avec["score"] >= 14),
        ("1er essai : le drive est bien parti", g.get("essai") == 1),
        (f"{avec['nom']} a déjà réussi un FG", bool(avec.get("fg"))),
    ]
    ligne = (f"{avec['nom']} team total du {_e(g['periode'])} quart over {avec['pts_q'] + 2.5}, "
             f"ou handicap du quart qui couvre avec 1 FG")
    return _alerte(g, "spq", f"Spread / TT {_e(g['periode'])} quart", crit, ligne, f"q{g['periode']}", bonus)


def nfl_under_fin(g):
    if g["periode"] != 4 or not (120 <= g["sec"] <= 300):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    ecart = avec["score"] - sans["score"]
    y = g.get("yds_td")
    if g["sec"] > 240:
        zone, txt = _entre(y, 65, 100), "vers sa 35 et moins (5 min)"
    elif g["sec"] > 150:
        zone, txt = _entre(y, 50, 65), "entre sa 35 et le milieu (3-4 min)"
    else:
        zone, txt = _entre(y, 40, 50), "entre le milieu et la 40 adverse (2 min)"
    crit = [
        (f"{avec['nom']} mène ({ecart:+d}) et a le ballon", ecart >= 1),
        (f"Position : {_pos(g)} · visé {txt}", zone),
        (f"Pas de blowout (écart {ecart}, 17+ = attention)", None if ecart >= 17 else True),
    ]
    bonus = [
        (f"Écart premium 1-2 ou 9-10-11 (1 FG à donner) : {ecart}", ecart in (1, 2, 9, 10, 11)),
        (f"{sans['nom']} n'a plus de temps mort", sans.get("timeouts") == 0),
        ("1er essai : il reste tout un drive à écouler", g.get("essai") == 1),
    ]
    ligne = ("Under game total : no next points si l'adversaire ne prendrait pas le FG, sinon couvrir 3 pts · "
             f"bon RB pour closer chez {avec['nom']} ?")
    return _alerte(g, "underfin", "Under fin de partie", crit, ligne, bonus=bonus)


def nfl_premium_ml(g):
    if g["periode"] != 4 or not (20 <= g["sec"] <= 180):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    deficit = sans["score"] - avec["score"]
    y = g.get("yds_td")
    if g["sec"] <= 60:
        zone, cote = _entre(y, 40, 55), "1.7+"
    elif g["sec"] >= 120:
        zone, cote = _entre(y, 55, 70), "2.4+"
    else:
        zone, cote = _entre(y, 40, 70), "2.0+"
    crit = [
        (f"{avec['nom']} perd par 1 ou 2 ({deficit})", deficit in (1, 2)),
        (f"{avec['nom']} a le ballon · {_pos(g)} (sa 30 et moins = trop loin)", zone),
    ]
    bonus = [
        (f"Déjà proche du FG range ({_pos(g)})", _entre(y, 0, 45) is True),
        (f"{avec['nom']} a encore des temps morts ({avec.get('timeouts')})", bool(avec.get("timeouts"))),
        (f"{avec['nom']} a déjà réussi un FG (kicker en confiance)", bool(avec.get("fg"))),
    ]
    ligne = f"{avec['nom']} moneyline, cote {cote} · connais le range du kicker et le timing des essais"
    return _alerte(g, "pml", "Premium Moneyline", crit, ligne, bonus=bonus)


def nfl_qb_passes(g):
    if g["periode"] != 4 or not (360 <= g["sec"] <= 420):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    deficit = sans["score"] - avec["score"]
    crit = [
        (f"{avec['nom']} perd de 2 possessions+ ({deficit}, 9+)", deficit >= 9),
        (f"Urgence sans abandon ({deficit}, 24 et moins)", deficit <= 24),
        (f"{avec['nom']} a le ballon", True),
    ]
    bonus = [
        (f"Déficit de 9 à 16 : le match reste jouable", 9 <= deficit <= 16),
        (f"Ballon loin des buts ({_pos(g)}) : beaucoup de jeux à venir", _entre(g.get("yds_td"), 60, 100) is True),
    ]
    ligne = f"QB {avec['nom']} over pass attempts (la ligne doit gagner avec 5-6 passes par possession potentielle)"
    return _alerte(g, "qb", "QB pass attempts", crit, ligne, bonus=bonus)


def nfl_rb_course(g):
    if g["periode"] != 4 or not (330 <= g["sec"] <= 390):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    ecart = avec["score"] - sans["score"]
    crit = [
        (f"{avec['nom']} mène ({ecart:+d}) et a le ballon", ecart >= 1),
    ]
    bonus = [
        (f"Avance de 4 à 16 : {avec['nom']} va écouler le temps", 4 <= ecart <= 16),
        ("1er essai : tout un drive au sol à venir", g.get("essai") == 1),
    ]
    ligne = f"RB de confiance de {avec['nom']} over rush attempts ou rushing yards (celui qui ferme les matchs)"
    return _alerte(g, "rb", "RB rush attempts / yards", crit, ligne, bonus=bonus)


def nfl_te_rb_recept(g):
    if not ((g["periode"] == 3 and g["sec"] <= 180) or (g["periode"] == 4 and g["sec"] >= 300)):
        return None
    a, b, avec, sans = _nfl_equipes(g)
    if not avec:
        return None
    ecart = avec["score"] - sans["score"]
    crit = [
        (f"{avec['nom']} mène de 2 possessions max ({ecart:+d}, 1 à 16) et a le ballon", 1 <= ecart <= 16),
    ]
    bonus = [
        (f"2e et long ou 3e essai : passe courte au TE / RB probable", (g.get("essai") == 2 and (g.get("distance") or 0) >= 7) or g.get("essai") == 3),
    ]
    ligne = (f"TE ou RB de {avec['nom']} qui capte bien dans ce match : over réceptions (1 pour gagner) "
             "ou receiving yards (5 verges et moins pour gagner)")
    return _alerte(g, "terb", "TE / RB receiving", crit, ligne, bonus=bonus)


def ncaab_prolongation(g):
    """Alerte d'information : un match NCAAB masculin entre en prolongation (une fois par prolongation)."""
    if g["periode"] < 3:
        return None
    n = g["periode"] - 2
    a, b = g["equipes"]
    a_ = _alerte(g, "ot", f"Prolongation{'' if n == 1 else f' n° {n}'}", [],
                 f"Match en prolongation ({a['nom']} {a['score']} – {b['score']} {b['nom']}) : regarde les lignes de l'OT dans Bet365",
                 f"ot{n}")
    a_["info"] = True
    return a_


def ncaab_ot_over(g):
    """Over en prolongation : l'équipe qui perd par 6 à 10 foule à chaque possession. Bet365 ferme la ligne à 1:30."""
    if g["periode"] < 3 or not (95 <= g["sec"] <= 180):
        return None
    n = g["periode"] - 2
    m, t = _meneur(g)
    ecart = m["score"] - t["score"]
    total = m["score"] + t["score"]
    if 6 <= ecart <= 10:
        mise, code, ok = "bet complet (4 à 5U)", "otover", True
    else:
        return None   # écart hors de 6 à 10 : pas d'alerte (tous les critères doivent être cochés)
    crit = [
        (f"Écart {ecart} (6 à 10 · {t['nom']} va fouler à chaque possession)" if ok else
         f"Écart {ecart} : sous la zone de 6 à 10, mise réduite", ok),
        ("Avant 1:30 : Bet365 ferme la ligne à 1:30", True),
    ]
    bonus = [
        (f"{m['nom']} bon aux LF : {_fmt_pct(m)} (75 %+), c'est lui qui va tirer", _lf_ok(m)),
        (f"Écart de 7 à 9 : {t['nom']} doit absolument fouler", 7 <= ecart <= 9),
    ]
    ligne = f"Game total over {total + 7.5} environ (gagne avec ~8 pts en 1:30) · mise : {mise} · VITE : ligne fermée à 1:30"
    return _alerte(g, code, f"Over prolongation{'' if n == 1 else f' n° {n}'}", crit, ligne, f"ot{n}", bonus)


REGLES_NFL = [nfl_fg_1h, nfl_tt_1h, nfl_under_quart, nfl_spread_quart, nfl_under_fin,
              nfl_premium_ml, nfl_qb_passes, nfl_rb_course, nfl_te_rb_recept]


def tableau_nfl(g):
    out = []
    if g.get("possession"):
        ess = f" · {_e(g['essai'])} & {g['distance']}" if g.get("essai") else ""
        out.append(f"🏈 Ballon : {g['possession']} · {_pos(g)}{ess}" + (" · red zone" if g.get("zone_rouge") else ""))
    for t in g["equipes"]:
        fg = "" if t.get("fg") is None else f" · {t['fg']} FG"
        to = "" if t.get("timeouts") is None else f" · {t['timeouts']} temps morts"
        out.append(f"• {t['nom']} : {t['score']} pts ({t['pts_q']} ce quart){fg}{to}")
    return out


REGLES = {
    "ncaab": [ncaab_prolongation, ncaab_ot_over, ncaab_tt_pre, ncaab_tt_over, ncaab_gt_over, ncaab_gt_under, ncaab_spread_hack, ncaab_ml_comeback],
    "ncaaw": [ncaaw_tt_pre, ncaaw_tt_over, ncaaw_gt_over],
    "nfl": REGLES_NFL,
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
    """Retourne seulement les alertes dont TOUS les critères sont cochés (une donnée inconnue bloque l'alerte)."""
    out = []
    if "sec_espn" not in g:
        g = temps_reel(g)
    for f in REGLES[g["ligue"]]:
        a = f(g)
        if a and g["ligue"] == "ncaab" and not a.get("info") and S["ncaab_fautes_min"]:
            fa = [t.get("fautes_per") for t in g["equipes"]]
            ok = None not in fa and min(fa) >= S["ncaab_fautes_min"]
            a["criteres"].insert(0, (f"Double bonus des deux côtés : {fa[0] if fa[0] is not None else '?'} et "
                                     f"{fa[1] if fa[1] is not None else '?'} fautes ({S['ncaab_fautes_min']}+ chacune)", ok))
        if a and all(ok is True for _, ok in a["criteres"]):
            out.append(a)
    return out


def tableau(g):
    """Fautes, points et % LF de chaque équipe (2e demie chez les gars, quart en cours chez les filles)."""
    if g["ligue"] == "nfl":
        return tableau_nfl(g)
    if g["ligue"] == "ncaab":
        per = "2e demie" if g["periode"] == 2 else "prolongation (les fautes de la 2e demie comptent aussi pour le bonus)"
    else:
        per = f"{g['periode']}e quart"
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
    per = ("2e demie" if g["periode"] == 2 else ("prolongation" if g["periode"] == 3 else f"prolongation n° {g['periode'] - 2}")) if g["ligue"] == "ncaab" else f"{_e(g['periode'])} quart"
    icone = "⏱️" if a.get("info") else ("🟡" if a.get("pre") else ("🏈" if g["ligue"] == "nfl" else "🏀"))
    def nom(t):
        return (f"#{t['rang']} " if t.get("rang") else "") + t["nom"] + (f" ({t['fiche']})" if t.get("fiche") else "")
    lignes = [f"{icone} {a['titre']} ({g['ligue'].upper()})",
              f"{nom(a_)} {a_['score']} – {b_['score']} {nom(b_)} · ≈{mm}:{ss:02d} en vrai · {per}"
              + (f" ({g.get('source', 'source')} {em}:{es:02d}" + (", chrono arrêté" if g.get("horloge_arretee") else "") + ")" if S["avance"] else "")]
    if not a.get("pre") and not a.get("info"):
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
    if a.get("pre"):
        lignes.append("Pas encore le moment de miser : attends l'alerte 🏀.")
    elif not a.get("info"):
        lignes.append("Vérifie la ligne dans Bet365 avant de miser.")
    return "\n".join(lignes)
