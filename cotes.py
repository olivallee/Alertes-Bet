"""Cotes en direct via The Odds API (https://the-odds-api.com) — accès officiel, clé gratuite.

Une seule requête (1 crédit) par alerte qui passe TOUS les critères : le programme va chercher
la ligne actuelle chez les books américains et la compare à la ligne visée par la stratégie.
Rien n'est misé automatiquement.
"""
import difflib
import json
import os
import re
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.the-odds-api.com/v4"
SPORT = {"ncaab": "basketball_ncaab", "ncaaw": "basketball_wncaab", "nfl": "americanfootball_nfl"}
RESERVE = 15          # on arrête d'utiliser l'API sous ce nombre de crédits restants
RESTANTS = {"n": None}
_EVENTS = {}          # cache des matchs (gratuit, rafraîchi aux 10 min)
_COTES = {}           # cache des cotes (60 s) pour ne pas payer deux fois la même chose


def cle():
    return (os.environ.get("ODDS_API_KEY") or "").strip()


def _get(chemin, params):
    params = dict(params, apiKey=cle())
    url = f"{API}{chemin}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "alertes-edp"})
    with urllib.request.urlopen(req, timeout=8) as r:
        rest = r.headers.get("x-requests-remaining")
        if rest is not None:
            try:
                RESTANTS["n"] = int(float(rest))
            except ValueError:
                pass
        return json.loads(r.read().decode("utf-8"))


def _norm(s):
    return re.sub(r"[^a-z0-9 ]", "", (s or "").lower().replace("&", "and").replace("st.", "state")).strip()


def _sim(a, b):
    return difflib.SequenceMatcher(None, _norm(a), _norm(b)).ratio()


def _noms(t):
    return [n for n in (t.get("nom_complet"), t.get("nom")) if n]


def _match_equipe(t, nom_api):
    return max((_sim(n, nom_api) for n in _noms(t)), default=0)


def trouver_match(g):
    """L'événement The Odds API qui correspond au match ESPN (comparaison des noms d'équipes)."""
    sport = SPORT[g["ligue"]]
    c = _EVENTS.get(sport)
    if not c or time.time() - c[0] > 600:
        c = (time.time(), _get(f"/sports/{sport}/events", {}))
        _EVENTS[sport] = c
    a, b = g["equipes"]
    meilleur, score = None, 0
    for ev in c[1]:
        h, v = ev.get("home_team"), ev.get("away_team")
        s = max((_match_equipe(a, h) + _match_equipe(b, v)) / 2, (_match_equipe(a, v) + _match_equipe(b, h)) / 2)
        if s > score:
            meilleur, score = ev, s
    return meilleur if score >= 0.72 else None


MARCHE = {"total_over": "totals", "total_under": "totals", "equipe_over": "team_totals",
          "marge": "spreads", "gagne": "h2h"}


def _cote(p):
    p = int(round(p))
    return f"+{p}" if p > 0 else str(p)


def _pt(x):
    return f"{x:g}"


def lignes(g, ref):
    """Retourne le texte à ajouter à l'alerte, ou None si rien d'utile (pas de clé, pas de marché, pas de crédits)."""
    if not cle() or not ref or ref.get("type") not in MARCHE:
        return None
    if RESTANTS["n"] is not None and RESTANTS["n"] < RESERVE:
        return f"💲 Cotes non vérifiées : il reste {RESTANTS['n']} crédits The Odds API ce mois-ci."
    ev = trouver_match(g)
    if not ev:
        return "💲 Cotes : match introuvable chez The Odds API."
    marche = MARCHE[ref["type"]]
    k = (ev["id"], marche)
    if k not in _COTES or time.time() - _COTES[k][0] > 60:
        data = _get(f"/sports/{SPORT[g['ligue']]}/events/{ev['id']}/odds",
                    {"regions": "us", "markets": marche, "oddsFormat": "american"})
        _COTES[k] = (time.time(), data)
    data = _COTES[k][1]

    # équipe concernée (pour team total, spread, moneyline) → son nom chez The Odds API
    eq_api = None
    if ref.get("equipe"):
        t = next(x for x in g["equipes"] if x["id"] == ref["equipe"])
        eq_api = max((ev["home_team"], ev["away_team"]), key=lambda n: _match_equipe(t, n))

    offres = []  # (book, point, prix)
    for bk in data.get("bookmakers", []):
        for m in bk.get("markets", []):
            if m.get("key") != marche:
                continue
            for o in m.get("outcomes", []):
                nom, desc = o.get("name"), o.get("description")
                if ref["type"] == "total_over" and nom == "Over" or ref["type"] == "total_under" and nom == "Under":
                    offres.append((bk["title"], o.get("point"), o["price"]))
                elif ref["type"] == "equipe_over" and nom == "Over" and desc == eq_api:
                    offres.append((bk["title"], o.get("point"), o["price"]))
                elif ref["type"] in ("marge", "gagne") and nom == eq_api:
                    offres.append((bk["title"], o.get("point"), o["price"]))
    if not offres:
        return "💲 Cotes : aucun book n'offre ce marché en direct en ce moment."

    if ref["type"] == "gagne":
        offres.sort(key=lambda x: -x[2])
        books = " · ".join(f"{b} {_cote(p)}" for b, _, p in offres[:3])
        return f"💲 ML {ref['nom']} en direct : {books}"

    offres = [o for o in offres if o[1] is not None]
    if not offres:
        return None
    if ref["type"] in ("total_over", "equipe_over"):
        offres.sort(key=lambda x: (x[1], -x[2]))                 # ligne la plus basse = meilleure pour un over
        cible, ok = ref["ligne"], lambda p: p <= ref["ligne"]
        sens = "o"
    elif ref["type"] == "total_under":
        offres.sort(key=lambda x: (-x[1], -x[2]))                # ligne la plus haute = meilleure pour un under
        cible, ok = ref["ligne"], lambda p: p >= ref["ligne"]
        sens = "u"
    else:  # marge → spread équivalent
        cible = -ref["ligne"]
        offres.sort(key=lambda x: (-x[1], -x[2]))                # le plus de points reçus = meilleur
        ok, sens = (lambda p: p >= cible), ""
    fmt = (lambda p: f"{sens}{_pt(p)}") if sens else (lambda p: f"{p:+g}")
    med = statistics.median(o[1] for o in offres)
    books = " · ".join(f"{b} {fmt(p)} ({_cote(c)})" for b, p, c in offres[:3])
    meilleur = offres[0][1]
    qui = f"{ref['nom']} " if ref.get("nom") else ""
    verdict = (f"✅ meilleure ligne {fmt(meilleur)}, dans ta cible ({fmt(cible)})" if ok(meilleur)
               else f"❌ lignes déjà au-delà de ta cible ({fmt(cible)}) : passe ou attends")
    return (f"💲 Lignes en direct {qui}(médiane {fmt(med)}) : {books}\n{verdict}")


def verifier():
    """Pour --test-telegram : la clé fonctionne-t-elle, combien de crédits restent ?"""
    if not cle():
        return "💲 Cotes : pas de clé ODDS_API_KEY (optionnel)."
    try:
        _get("/sports", {})
        return f"💲 Clé The Odds API OK · {RESTANTS['n'] if RESTANTS['n'] is not None else '?'} crédits restants ce mois-ci."
    except urllib.error.HTTPError as e:
        return f"💲 Clé The Odds API refusée (erreur {e.code}) : vérifie le secret ODDS_API_KEY."
    except Exception as e:
        return f"💲 The Odds API injoignable ({e})."
