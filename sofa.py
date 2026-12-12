"""Source Sofascore (API publique non officielle, peut bloquer ou changer sans avertissement).

Sert à deux choses :
  1. trouver les matchs NCAA en cours qui ne sont pas sur ESPN;
  2. compléter les fautes par période quand ESPN ne les donne pas.
"""
import json, re, urllib.request

BASE = "https://api.sofascore.com/api/v1"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
      "Accept": "application/json", "Referer": "https://www.sofascore.com/"}


def _get(path):
    req = urllib.request.Request(BASE + path, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def ligue_de(ev):
    """'ncaab', 'ncaaw' ou None selon le tournoi."""
    t = ev.get("tournament") or {}
    nom = " ".join([t.get("name", ""), (t.get("uniqueTournament") or {}).get("name", "")]).lower()
    if "ncaa" not in nom:
        return None
    return "ncaaw" if ("women" in nom or "femmes" in nom or "(w)" in nom) else "ncaab"


def periode_de(ev):
    m = re.search(r"(\d+)", ev.get("lastPeriod") or "")
    if m:
        return int(m.group(1))
    desc = ((ev.get("status") or {}).get("description") or "").lower()
    m = re.search(r"(\d)", desc)
    return int(m.group(1)) if m else None


def secondes_restantes(ev, periode):
    """Temps restant dans la période, si Sofascore le fournit; sinon None."""
    t = ev.get("time") or {}
    long_ = t.get("periodLength")
    joue = t.get("played")
    if long_ and joue is not None and periode:
        reste = long_ * periode - joue
        if 0 <= reste <= long_:
            return float(reste)
    return None


def matchs_en_cours():
    d = _get("/sport/basketball/events/live")
    out = []
    for ev in d.get("events", []):
        lg = ligue_de(ev)
        if not lg:
            continue
        per = periode_de(ev)
        out.append({"source": "sofascore", "ligue": lg, "id": f"sofa{ev['id']}", "sofa_id": ev["id"],
                    "periode": per, "sec": secondes_restantes(ev, per), "ev": ev})
    return out


def _periodes(stats):
    """Retourne la liste des blocs de stats par période, sans 'ALL', dans l'ordre."""
    return [p for p in stats.get("statistics", []) if (p.get("period") or "").upper() != "ALL"]


def _item(bloc, *mots):
    for g in bloc.get("groups", []):
        for it in g.get("statisticsItems", []):
            n = (it.get("name") or "").lower()
            if any(m in n for m in mots):
                return it
    return None


def _num(v):
    m = re.match(r"\s*(\d+)", str(v))
    return int(m.group(1)) if m else None


def _lf(v):
    m = re.match(r"\s*(\d+)\s*/\s*(\d+)", str(v))
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def stats(sofa_id, periode):
    """{'fautes': (dom, ext) dans la période, 'lf': ((made, att) dom, (made, att) ext)}"""
    s = _get(f"/event/{sofa_id}/statistics")
    out = {"fautes": (None, None), "lf": ((None, None), (None, None))}
    pers = _periodes(s)
    if periode and len(pers) >= periode:
        it = _item(pers[periode - 1], "foul")
        if it:
            out["fautes"] = (_num(it.get("home")), _num(it.get("away")))
    tout = next((p for p in s.get("statistics", []) if (p.get("period") or "").upper() == "ALL"), None)
    if tout:
        it = _item(tout, "free throw")
        if it:
            out["lf"] = (_lf(it.get("home")), _lf(it.get("away")))
    return out


def etat(m):
    """État complet d'un match trouvé seulement sur Sofascore."""
    ev, per = m["ev"], m["periode"]
    st = stats(m["sofa_id"], per)
    equipes = []
    for i, cote in enumerate(("home", "away")):
        sc = ev.get(f"{cote}Score") or {}
        made, att = st["lf"][i]
        equipes.append({"nom": (ev.get(f"{cote}Team") or {}).get("shortName") or (ev.get(f"{cote}Team") or {}).get("name", "?"),
                        "score": int(sc.get("current") or 0),
                        "pts_per": int(sc.get(f"period{per}") or 0),
                        "fautes_per": st["fautes"][i],
                        "lf_pct": (100 * made / att) if att else None, "lf_tentes": att or 0})
    return {"ligue": m["ligue"], "id": m["id"], "periode": per, "sec": m["sec"],
            "equipes": equipes, "possession": None, "source": "Sofascore"}
