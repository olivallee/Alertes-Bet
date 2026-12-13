"""Suivi du rendement des alertes : enregistre chaque alerte, vérifie le résultat final sur ESPN, fait le bilan.

Le résultat est THÉORIQUE : chaque alerte est notée contre une « ligne de référence » tirée de la stratégie
(ex. Team Total Over NCAAB : score de l'équipe + 9.5). Ce ne sont pas tes vrais bets (ceux-là sont dans ton Bet Tracker).
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

FICHIER = Path(__file__).resolve().parent / "resultats.json"

# Nom affiché dans le bilan pour chaque code d'alerte
NOMS = {
    "tt": "Team Total Over", "gto": "Game Total Over", "gtu": "Game Total Under", "hack": "Spread Hack",
    "cbml": "Comeback moneyline", "cbsp": "Comeback handicap +6.5",
    "otover": "Over prolongation (6-10)", "otover5": "Over prolongation (écart 5)", "otover1u": "Over prolongation (1U)",
    "wtt": "Team Total Over 4e quart", "wgto": "Game Total Over 4e quart",
    "fg1h": "Over FG 1st half", "tt1h": "TT over 1st half", "underq": "Under 1er/3e quart",
    "spq": "Spread / TT 1er/3e quart", "underfin": "Under fin de partie", "pml": "Premium Moneyline",
}
LIGUE = {"ncaab": "NCAAB", "ncaaw": "NCAAW", "nfl": "NFL"}
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def charger():
    try:
        return json.loads(FICHIER.read_text(encoding="utf-8"))
    except Exception:
        return []


def sauver(liste):
    FICHIER.write_text(json.dumps(liste, ensure_ascii=False, indent=1), encoding="utf-8")


def jour_de_match(dt):
    """Un match qui finit après minuit compte pour la veille (coupure à 5 h)."""
    return (dt - timedelta(hours=5)).strftime("%Y-%m-%d")


def _idx(g, nom):
    for i, t in enumerate(g["equipes"]):
        if t["nom"] == nom:
            return i
    return None


def _meneur_idx(g):
    a, b = g["equipes"]
    return (0, 1) if a["score"] >= b["score"] else (1, 0)


def reference(g, a):
    """La ligne de référence contre laquelle l'alerte sera notée, ou None si on ne peut pas la noter."""
    code = a.get("code", "")
    fen = a.get("fen", "")
    eq = g["equipes"]
    total = eq[0]["score"] + eq[1]["score"]
    if g["ligue"] in ("ncaab", "ncaaw"):
        m, t = _meneur_idx(g)
        ms = eq[m]["score"]
        if code == "tt":
            return {"type": "equipe_over", "equipe": eq[m]["id"], "nom": eq[m]["nom"], "ligne": ms + 9.5}
        if code == "wtt":
            return {"type": "equipe_over", "equipe": eq[m]["id"], "nom": eq[m]["nom"], "ligne": ms + 6.5}
        if code == "gto":
            return {"type": "total_over", "ligne": total + {"4": 19.5, "3": 14.5, "2": 10.5}.get(fen, 14.5)}
        if code == "wgto":
            return {"type": "total_over", "ligne": total + {"4": 15.5, "3": 12.5, "2": 8.5}.get(fen, 12.5)}
        if code == "gtu":
            return {"type": "total_under", "ligne": total + {"4": 18.5, "3": 15.5, "2": 11.5}.get(fen, 15.5)}
        if code == "hack":
            return {"type": "marge", "equipe": eq[m]["id"], "nom": eq[m]["nom"], "ligne": 4.5}
        if code == "cbml":
            return {"type": "gagne", "equipe": eq[t]["id"], "nom": eq[t]["nom"]}
        if code == "cbsp":
            return {"type": "marge", "equipe": eq[t]["id"], "nom": eq[t]["nom"], "ligne": -6.5}
        if code.startswith("otover"):
            return {"type": "total_over", "ligne": total + 7.5}
        return None
    if g["ligue"] == "nfl":
        if code == "fg1h":
            fg = [t.get("fg_1h") for t in eq]
            if None in fg:
                return None
            return {"type": "fg_1h_over", "ligne": sum(fg) + 0.5}
        if code.startswith("tt1h"):
            i = _idx(g, code[4:])
            if i is None:
                return None
            return {"type": "demie_over", "equipe": eq[i]["id"], "nom": eq[i]["nom"], "ligne": eq[i]["score"] + 2.5}
        if code == "underq":
            return {"type": "quart_sans_points", "quart": g["periode"], "total_q": eq[0]["pts_q"] + eq[1]["pts_q"]}
        if code == "spq":
            i = _idx(g, g.get("possession"))
            if i is None:
                return None
            return {"type": "quart_over", "quart": g["periode"], "equipe": eq[i]["id"], "nom": eq[i]["nom"],
                    "ligne": eq[i]["pts_q"] + 2.5}
        if code == "underfin":
            return {"type": "sans_points", "total": total}
        if code == "pml":
            i = _idx(g, g.get("possession"))
            return None if i is None else {"type": "gagne", "equipe": eq[i]["id"], "nom": eq[i]["nom"]}
        return None  # props de joueurs : pas de données pour les noter
    return None


def enregistrer(g, a, etoiles, maintenant):
    """Ajoute l'alerte au fichier de résultats (une seule fois par clé)."""
    if a.get("pre") or a.get("info") or g.get("source") != "ESPN":
        return
    liste = charger()
    if any(r["cle"] == a["cle"] for r in liste):
        return
    eq = g["equipes"]
    liste.append({
        "cle": a["cle"], "date": jour_de_match(maintenant), "heure": maintenant.strftime("%H:%M"),
        "ligue": g["ligue"], "event": g["id"], "code": a.get("code"), "strategie": a["titre"],
        "match": f"{eq[0]['nom']} {eq[0]['score']}-{eq[1]['score']} {eq[1]['nom']}",
        "etoiles": etoiles, "reference": reference(g, a), "statut": "en attente",
    })
    sauver(liste)


# ---------------- résolution ----------------

def _final(resume):
    """(terminé, {team_id: {score, quarts[], fg_1h}})"""
    comp = ((resume.get("header") or {}).get("competitions") or [{}])[0]
    st = ((comp.get("status") or {}).get("type") or {})
    fini = st.get("completed") or st.get("state") == "post"
    eq = {}
    for c in comp.get("competitors") or []:
        tid = (c.get("team") or {}).get("id") or c.get("id")
        quarts = []
        for x in c.get("linescores") or []:
            v = x.get("value", x.get("displayValue"))
            try:
                quarts.append(int(float(v)))
            except (TypeError, ValueError):
                quarts.append(0)
        eq[tid] = {"score": int(float(c.get("score") or 0)), "quarts": quarts, "fg_1h": 0}
    for p in resume.get("scoringPlays") or []:
        typ = p.get("type") or {}
        if (typ.get("abbreviation") == "FG" or "field goal" in (typ.get("text") or "").lower()) \
                and ((p.get("period") or {}).get("number") or 0) <= 2:
            tid = (p.get("team") or {}).get("id")
            if tid in eq:
                eq[tid]["fg_1h"] += 1
    return bool(fini), eq


def _noter(ref, eq):
    """'gagné' / 'perdu' / 'nul' selon la ligne de référence et le résultat final."""
    ids = list(eq)
    if len(ids) != 2:
        return None
    total = sum(e["score"] for e in eq.values())
    autre = lambda tid: eq[ids[1] if tid == ids[0] else ids[0]]
    typ = ref["type"]
    if typ == "total_over":
        v, l = total, ref["ligne"]
    elif typ == "total_under":
        v, l = -total, -ref["ligne"]
    elif typ == "equipe_over":
        v, l = eq[ref["equipe"]]["score"], ref["ligne"]
    elif typ == "marge":
        v, l = eq[ref["equipe"]]["score"] - autre(ref["equipe"])["score"], ref["ligne"]
    elif typ == "gagne":
        v, l = eq[ref["equipe"]]["score"] - autre(ref["equipe"])["score"], 0
    elif typ == "fg_1h_over":
        v, l = sum(e["fg_1h"] for e in eq.values()), ref["ligne"]
    elif typ == "demie_over":
        v, l = sum(eq[ref["equipe"]]["quarts"][:2]), ref["ligne"]
    elif typ == "quart_over":
        q = eq[ref["equipe"]]["quarts"]
        v, l = (q[ref["quart"] - 1] if len(q) >= ref["quart"] else 0), ref["ligne"]
    elif typ == "quart_sans_points":
        n = ref["quart"] - 1
        v = sum(e["quarts"][n] if len(e["quarts"]) > n else 0 for e in eq.values())
        return "gagné" if v == ref["total_q"] else "perdu"
    elif typ == "sans_points":
        return "gagné" if total == ref["total"] else "perdu"
    else:
        return None
    return "gagné" if v > l else ("nul" if v == l else "perdu")


def resoudre(get, url_resume):
    """Vérifie sur ESPN les alertes en attente dont le match est terminé. Retourne le nombre résolu."""
    liste = charger()
    faits, cache = 0, {}
    for r in liste:
        if r["statut"] != "en attente":
            continue
        if not r.get("reference"):
            r["statut"] = "non suivi"
            faits += 1
            continue
        k = (r["ligue"], r["event"])
        if k not in cache:
            try:
                cache[k] = _final(get(url_resume(r["ligue"]), {"event": r["event"]}))
            except Exception as e:
                print(f"[bilan] {r['match']} : résultat illisible ({e})")
                cache[k] = (False, {})
        fini, eq = cache[k]
        if not fini:
            continue
        res = _noter(r["reference"], eq)
        if res:
            r["statut"] = res
            r["final"] = " – ".join(str(e["score"]) for e in eq.values())
            faits += 1
    sauver(liste)
    return faits


# ---------------- bilan ----------------

def _fiche(rs):
    g = sum(1 for r in rs if r["statut"] == "gagné")
    p = sum(1 for r in rs if r["statut"] == "perdu")
    n = sum(1 for r in rs if r["statut"] == "nul")
    pct = f" ({100 * g / (g + p):.0f} %)" if g + p else ""
    return f"{g}-{p}" + (f"-{n}" if n else "") + pct


def bilan(jour):
    liste = [r for r in charger() if r["statut"] in ("gagné", "perdu", "nul", "en attente")]
    du_jour = [r for r in liste if r["date"] == jour]
    a, m, j = jour.split("-")
    lignes = [f"📈 Bilan du {int(j)} {MOIS[int(m) - 1]}"]
    if du_jour:
        attente = sum(1 for r in du_jour if r["statut"] == "en attente")
        lignes.append(f"Aujourd'hui : {_fiche(du_jour)}" + (f" · {attente} en attente" if attente else ""))
    else:
        lignes.append("Aujourd'hui : aucune alerte notée")
    lignes.append("")
    lignes.append("Par stratégie (aujourd'hui · total) :")
    groupes = {}
    for r in liste:
        nom = f"{LIGUE.get(r['ligue'], r['ligue'])} {NOMS.get(r['code'].rstrip('ABCDEFGHIJKLMNOPQRSTUVWXYZ') if r['code'] else '', r['strategie'])}"
        groupes.setdefault(nom, []).append(r)
    for nom in sorted(groupes):
        rs = groupes[nom]
        auj = [r for r in rs if r["date"] == jour]
        lignes.append(f"• {nom} : {_fiche(auj) if auj else '—'} · {_fiche(rs)}")
    lignes.append("")
    lignes.append(f"Total depuis le début : {_fiche(liste)}")
    par_etoiles = []
    for n in (5, 4, 3, 2, 1):
        rs = [r for r in liste if r.get("etoiles") == n]
        if rs:
            par_etoiles.append(f"{n}⭐ {_fiche(rs)}")
    if par_etoiles:
        lignes.append("Par étoiles : " + " · ".join(par_etoiles))
    lignes.append("")
    lignes.append("Résultats théoriques selon la ligne de référence de chaque stratégie, pas tes vrais bets.")
    return "\n".join(lignes)
