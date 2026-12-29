#!/usr/bin/env python3
"""Alertes live NCAAB / NCAAW → Telegram.

Lance :  python3 edp_alertes.py
Test  :  python3 edp_alertes.py --test-telegram   (envoie un message de test)
         python3 edp_alertes.py --une-fois        (un seul passage, affiche ce qu'il voit)

Aucune librairie à installer : Python 3.9+ suffit.
Données : API publiques non officielles d'ESPN et de Sofascore (peuvent changer sans avertissement).
"""
import json, os, re, sys, time, urllib.error, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from regles import evaluer, message, confiance
import sofa
import cotes
import suivi

ICI = Path(__file__).parent
CONFIG = json.loads((ICI / "config.json").read_text(encoding="utf-8-sig"))
DEJA = ICI / "alertes_envoyees.json"
# Sur GitHub, le token et le chat_id viennent des « secrets » (jamais écrits dans les fichiers)
if CONFIG.get("odds_api_key") and not os.environ.get("ODDS_API_KEY"):
    os.environ["ODDS_API_KEY"] = CONFIG["odds_api_key"]
for cle, var in (("telegram_token", "TELEGRAM_TOKEN"), ("telegram_chat_id", "TELEGRAM_CHAT_ID")):
    if os.environ.get(var):
        CONFIG[cle] = os.environ[var]
# Nettoyage : enlève espaces et caractères invisibles collés avec le token (copie depuis Telegram Web, Notes…)
_tok = re.sub(r"[^0-9A-Za-z:_-]", "", str(CONFIG.get("telegram_token", "")))
if _tok.lower().startswith("bot") and ":" in _tok:
    _tok = _tok[3:]
CONFIG["telegram_token"] = _tok
CONFIG["telegram_chat_id"] = re.sub(r"[^0-9-]", "", str(CONFIG.get("telegram_chat_id", ""))) or str(CONFIG.get("telegram_chat_id", ""))


def erreur_telegram(e):
    """Explique en français une erreur renvoyée par Telegram."""
    try:
        desc = json.loads(e.read().decode("utf-8")).get("description", "")
    except Exception:
        desc = ""
    tok = CONFIG["telegram_token"]
    apercu = f"{tok[:4]}…{tok[-3:]} ({len(tok)} caractères)" if tok else "vide"
    if e.code in (401, 404):
        conseil = ("Telegram ne reconnaît pas ce token. Il doit ressembler à 1234567890:AAH… (environ 46 caractères). "
                   "Si tu as fait « Revoke » dans BotFather, l'ancien token ne marche plus : prends le nouveau.")
    elif e.code == 400 and "chat" in desc.lower():
        conseil = "Le token est bon, mais le chat_id est mauvais. Mets les chiffres reçus de ton bot dans config.json."
    elif e.code == 403:
        conseil = "Le token est bon, mais le bot n'a pas le droit de t'écrire : envoie « allo » à ton bot."
    else:
        conseil = ""
    return f"Erreur Telegram {e.code} {desc} · token lu : {apercu}. {conseil}"

try:
    from zoneinfo import ZoneInfo
    HE = ZoneInfo("America/Toronto")
except Exception:
    HE = None


def maintenant():
    """Heure de l'Est, même sur un serveur réglé en UTC."""
    return datetime.now(HE) if HE else datetime.now()


JOURNAL = []


def log(txt):
    print(txt)
    JOURNAL.append(txt)

ESPN = "https://site.api.espn.com/apis/site/v2/sports/{s}/{v}"
SPORT = {"ncaab": "basketball/mens-college-basketball", "ncaaw": "basketball/womens-college-basketball",
         "nfl": "football/nfl"}
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) edp-alertes/1.0"}


def get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def horloge(txt):
    """'4:05' -> 245 ; '38.2' -> 38.2"""
    txt = (txt or "0").strip()
    if ":" in txt:
        m, s = txt.split(":")
        return int(m) * 60 + float(s)
    try:
        return float(txt)
    except ValueError:
        return 0.0


def chat_id_valide(c):
    return bool(re.fullmatch(r"-?\d+", str(c or "").strip()))


def trouver_chat_id():
    """Lit les derniers messages envoyés au bot (24 dernières heures) et retourne le chat_id."""
    tok = CONFIG["telegram_token"].strip()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(erreur_telegram(e))
        return None
    for u in reversed(d.get("result", [])):
        m = u.get("message") or u.get("edited_message") or {}
        c = (m.get("chat") or {}).get("id")
        if c is not None:
            return str(c)
    print("Aucun message trouvé : écris « allo » à ton bot dans Telegram, puis relance le test.")
    return None


def telegram(texte, silencieux=False):
    tok, chat = CONFIG["telegram_token"].strip(), str(CONFIG.get("telegram_chat_id", "")).strip()
    if not chat_id_valide(chat):
        chat = trouver_chat_id()
        if not chat:
            return False
        CONFIG["telegram_chat_id"] = chat
    data = urllib.parse.urlencode({"chat_id": chat, "text": texte,
                                   "disable_notification": "true" if silencieux else "false"}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=data)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status == 200
    except urllib.error.HTTPError as e:
        print(erreur_telegram(e))
        return False
    except urllib.error.URLError as e:
        print(f"Impossible de joindre Telegram ({e.reason}). Vérifie la connexion internet du portable.")
        return False


# ---------------- lecture ESPN ----------------

def jours_espn():
    """Aujourd'hui; avant 5 h du matin, aussi hier (matchs de la côte Ouest qui finissent tard)."""
    n = maintenant()
    jours = [n.strftime("%Y%m%d")]
    if n.hour < 5:
        jours.append((n - timedelta(days=1)).strftime("%Y%m%d"))
    return jours


def evenements(ligue):
    vus, out = set(), []
    for jour in jours_espn():
        params = {"limit": 500, "dates": jour} if ligue == "nfl" else {"groups": 50, "limit": 500, "dates": jour}
        d = get(ESPN.format(s=SPORT[ligue], v="scoreboard"), params)
        for ev in d.get("events", []):
            if ev["id"] not in vus:
                vus.add(ev["id"])
                out.append(ev)
    return out


def matchs_restants():
    """Matchs en cours + matchs qui commencent dans les 5 prochaines heures. None si ESPN ne répond pas."""
    total, limite = 0, datetime.now(timezone.utc) + timedelta(hours=5)
    try:
        for ligue in CONFIG.get("ligues", ["ncaab", "ncaaw"]):
            for ev in evenements(ligue):
                etat = ev["competitions"][0]["status"]["type"]["state"]
                if etat == "in":
                    total += 1
                elif etat == "pre":
                    try:
                        debut = datetime.fromisoformat(ev["date"].replace("Z", "+00:00"))
                    except Exception:
                        debut = None
                    if debut is None or debut <= limite:
                        total += 1
    except Exception as e:
        print(f"[arrêt auto] ESPN ne répond pas : {e}")
        return None
    return total


def matchs_en_cours(ligue):
    out = []
    for ev in evenements(ligue):
        comp = ev["competitions"][0]
        st = comp["status"]
        if st["type"]["state"] != "in":
            continue
        out.append({"id": ev["id"], "periode": st.get("period", 0), "sec": horloge(st.get("displayClock")),
                    "comp": comp})
    return out


def _stat(stats, *noms):
    for s in stats:
        if s.get("name") in noms or s.get("abbreviation") in noms:
            return s.get("displayValue")
    return None


def fiche_de(c):
    """Fiche (victoires-défaites) et rang AP de l'équipe, tels qu'ESPN les donne dans le scoreboard."""
    recs = c.get("records") or []
    fiche = next((r.get("summary") for r in recs if r.get("type") in ("total", "overall") or r.get("name") in ("overall", "All Splits")), None)
    if not fiche and recs:
        fiche = recs[0].get("summary")
    rang = (c.get("curatedRank") or {}).get("current")
    return {"fiche": fiche, "rang": rang if isinstance(rang, int) and 1 <= rang <= 25 else None,
            "nom_complet": c["team"].get("displayName")}


def etat_complet(ligue, m):
    """Combine le scoreboard et le summary (box score + play-by-play)."""
    comp = m["comp"]
    resume = get(ESPN.format(s=SPORT[ligue], v="summary"), {"event": m["id"]})
    box = {t["team"]["id"]: t.get("statistics", []) for t in resume.get("boxscore", {}).get("teams", [])}

    # fautes d'équipe dans la période en cours, comptées dans le play-by-play
    fautes = {}
    jeux = resume.get("plays") or []
    for p in jeux:
        num = (p.get("period") or {}).get("number")
        if ligue == "ncaab" and m["periode"] >= 3:
            if not num or num < 2:      # prolongation : les fautes de la 2e demie comptent encore
                continue
        elif num != m["periode"]:
            continue
        typ = ((p.get("type") or {}).get("text") or "").lower()
        if "foul" in typ and "technical" not in typ:
            tid = (p.get("team") or {}).get("id")
            if tid:
                fautes[tid] = fautes.get(tid, 0) + 1

    poss_id = (comp.get("situation") or {}).get("possession")
    equipes, poss = [], None
    for c in comp["competitors"]:
        tid = c["team"]["id"]
        nom = c["team"].get("shortDisplayName") or c["team"].get("displayName")
        ls = c.get("linescores") or []
        pts_per = int(float(ls[m["periode"] - 1]["value"])) if len(ls) >= m["periode"] else 0
        st = box.get(tid, [])
        lf = _stat(st, "freeThrowsMade-freeThrowsAttempted", "FT")
        made = att = None
        if lf and re.match(r"^\d+-\d+$", lf):
            made, att = map(int, lf.split("-"))
        pct = (100 * made / att) if att else None
        equipes.append({"id": tid, "nom": nom, "score": int(c.get("score") or 0), "pts_per": pts_per,
                        "fautes_per": fautes.get(tid, 0) if jeux else None,
                        "lf_pct": pct, "lf_tentes": att or 0, **fiche_de(c)})
        if poss_id and poss_id == tid:
            poss = nom
    return {"ligue": ligue, "id": m["id"], "periode": m["periode"], "sec": m["sec"],
            "equipes": equipes, "possession": poss}


def yds_td(texte, equipe_ballon):
    """« KC 25 » + ballon à KC -> 75 verges des buts ; « LV 30 » + ballon à KC -> 30 ; « 50 » -> 50."""
    m = re.search(r"([A-Za-z]{2,4})?\s*(\d{1,2})\s*$", (texte or "").strip())
    if not m:
        return None
    cote, n = (m.group(1) or "").upper(), int(m.group(2))
    if n == 50 or not cote:
        return 50 if n == 50 else None
    return 100 - n if cote == (equipe_ballon or "").upper() else n


def etat_nfl(m):
    """État d'un match NFL : scoreboard (situation) + résumé (field goals) au 2e quart seulement."""
    comp = m["comp"]
    sit = comp.get("situation") or {}
    par_id, equipes = {}, []
    for c in comp["competitors"]:
        ls = c.get("linescores") or []
        pts = lambda i: int(float(ls[i]["value"])) if len(ls) > i else 0
        t = {"id": c["team"]["id"], "nom": c["team"].get("abbreviation") or c["team"].get("shortDisplayName"),
             "score": int(c.get("score") or 0), "pts_q": pts(m["periode"] - 1), "pts_q1": pts(0),
             "fg": None, "fg_1h": None, "domicile": c.get("homeAway") == "home", **fiche_de(c)}
        t["timeouts"] = sit.get("homeTimeouts" if t["domicile"] else "awayTimeouts")
        par_id[t["id"]] = t
        equipes.append(t)
    if m["periode"] == 2:
        try:
            resume = get(ESPN.format(s=SPORT["nfl"], v="summary"), {"event": m["id"]})
            for t in equipes:
                t["fg"], t["fg_1h"] = 0, 0
            for p in resume.get("scoringPlays") or []:
                typ = p.get("type") or {}
                if typ.get("abbreviation") == "FG" or "field goal" in (typ.get("text") or "").lower():
                    t = par_id.get((p.get("team") or {}).get("id"))
                    if t:
                        t["fg"] += 1
                        if ((p.get("period") or {}).get("number") or 0) <= 2:
                            t["fg_1h"] += 1
        except Exception as e:
            print(f"[nfl] résumé {m['id']} illisible : {e}")
    poss = par_id.get(sit.get("possession"))
    return {"ligue": "nfl", "id": m["id"], "periode": m["periode"], "sec": m["sec"], "equipes": equipes,
            "possession": poss["nom"] if poss else None,
            "yds_td": yds_td(sit.get("possessionText"), poss["nom"]) if poss else None,
            "essai": sit.get("down") if (sit.get("down") or 0) > 0 else None, "distance": sit.get("distance"),
            "zone_rouge": bool(sit.get("isRedZone")), "source": "ESPN"}


def a_surveiller(ligue, m):
    """On ne télécharge le détail que dans les minutes qui comptent."""
    if ligue == "nfl":
        return 1 <= m["periode"] <= 4
    if ligue == "ncaab":
        return (m["periode"] == 2 and m["sec"] <= 11 * 60) or m["periode"] >= 3   # 3+ = prolongation
    return m["periode"] == 4 and m["sec"] <= 6 * 60


# ---------------- boucle ----------------

def charger_deja():
    try:
        d = json.loads(DEJA.read_text())
        jour = maintenant().strftime("%Y-%m-%d")
        return set(d.get(jour, [])), jour
    except Exception:
        return set(), maintenant().strftime("%Y-%m-%d")


def sauver_deja(deja, jour):
    DEJA.write_text(json.dumps({jour: sorted(deja)}))


def cle_score(periode, s1, s2):
    """Sert à reconnaître le même match dans ESPN et Sofascore."""
    return (periode, tuple(sorted((int(s1), int(s2)))))


def completer_fautes(g, sofa_m):
    """Si ESPN n'a pas les fautes, on les prend dans Sofascore (associées par score)."""
    if all(t["fautes_per"] is not None for t in g["equipes"]):
        return
    try:
        st = sofa.stats(sofa_m["sofa_id"], g["periode"])
    except Exception:
        return
    ev = sofa_m["ev"]
    par_score = {int((ev.get("homeScore") or {}).get("current") or 0): st["fautes"][0],
                 int((ev.get("awayScore") or {}).get("current") or 0): st["fautes"][1]}
    if len(par_score) == 2:  # scores différents : association sans ambiguïté
        for t in g["equipes"]:
            if t["fautes_per"] is None:
                t["fautes_per"] = par_score.get(t["score"])


def tous_les_etats(verbeux=False):
    """États des matchs à surveiller : ESPN d'abord, puis Sofascore pour ce qui manque."""
    ligues = CONFIG.get("ligues", ["ncaab", "ncaaw"])
    sofa_matchs = []
    if CONFIG.get("sofascore", True):
        try:
            sofa_matchs = [m for m in sofa.matchs_en_cours() if m["ligue"] in ligues]
        except Exception as e:
            log(f"[sofascore] indisponible : {e}")
    sofa_par_cle = {}
    for m in sofa_matchs:
        ev = m["ev"]
        k = cle_score(m["periode"], (ev.get("homeScore") or {}).get("current") or 0, (ev.get("awayScore") or {}).get("current") or 0)
        sofa_par_cle.setdefault((m["ligue"], k), []).append(m)

    etats, vus = [], set()
    for ligue in ligues:
        try:
            matchs = matchs_en_cours(ligue)
        except Exception as e:
            log(f"[{ligue}] ESPN indisponible : {e}")
            matchs = []
        if verbeux:
            log(f"[{ligue}] ESPN : {len(matchs)} match(s) en cours")
        for m in matchs:
            cs = m["comp"]["competitors"]
            k = (ligue, cle_score(m["periode"], cs[0].get("score") or 0, cs[1].get("score") or 0))
            doublons = sofa_par_cle.get(k, [])
            if len(doublons) == 1:
                vus.add(doublons[0]["id"])
            if not a_surveiller(ligue, m):
                continue
            try:
                g = etat_nfl(m) if ligue == "nfl" else etat_complet(ligue, m)
            except Exception as e:
                print(f"[{ligue}] match ESPN {m['id']} illisible : {e}")
                continue
            if len(doublons) == 1:
                completer_fautes(g, doublons[0])
            g["source"] = "ESPN"
            etats.append(g)

    seuls = [m for m in sofa_matchs if m["id"] not in vus]
    if verbeux:
        log(f"[sofascore] {len(sofa_matchs)} match(s) NCAA en cours, {len(seuls)} absent(s) d'ESPN")
    for m in seuls:
        if m["periode"] is None:
            continue
        if m["sec"] is None:
            if verbeux:
                ev = m["ev"]
                log(f"  (temps restant inconnu, ignoré) {ev.get('homeTeam', {}).get('name')} – {ev.get('awayTeam', {}).get('name')}")
            continue
        if not a_surveiller(m["ligue"], m):
            continue
        try:
            etats.append(sofa.etat(m))
        except Exception as e:
            print(f"[sofascore] match {m['id']} illisible : {e}")
    return etats


DERNIERE_LECTURE = {}   # id du match -> (période, secondes) à la lecture précédente
PROCHE = {"vrai": False}


def passage(deja, verbeux=False):
    nouvelles = 0
    PROCHE["vrai"] = False
    for g in tous_les_etats(verbeux):
        avant = DERNIERE_LECTURE.get(g["id"])
        g["horloge_arretee"] = avant == (g["periode"], g["sec"])
        DERNIERE_LECTURE[g["id"]] = (g["periode"], g["sec"])
        if g["sec"] <= 9 * 60:
            PROCHE["vrai"] = True
        if verbeux and g["ligue"] == "nfl":
            a, b = g["equipes"]
            log(f"  [NFL] {a['nom']} {a['score']}-{b['score']} {b['nom']} · Q{g['periode']} {int(g['sec'])}s · "
                f"ballon {g.get('possession') or '?'} ({g.get('yds_td') if g.get('yds_td') is not None else '?'} vg des buts) · FG {a.get('fg')}/{b.get('fg')}")
        elif verbeux:
            a, b = g["equipes"]
            log(f"  [{g['source']}] {a['nom']} {a['score']}-{b['score']} {b['nom']} · P{g['periode']} {int(g['sec'])}s · fautes {a['fautes_per']}/{b['fautes_per']}")
        for al in evaluer(g):
            if al["cle"] in deja:
                continue
            txt = message(g, al)
            if not al.get("pre") and not al.get("info"):
                try:
                    extra = cotes.lignes(g, suivi.reference(g, al))
                except Exception as e:
                    extra = None
                    print(f"[cotes] non disponibles ({e})")
                if extra:
                    pied = "Vérifie la ligne dans Bet365 avant de miser."
                    txt = txt.replace(pied, extra + "\n" + pied) if pied in txt else txt + "\n" + extra
            print(txt, "\n")
            try:
                telegram(txt)
            except Exception as e:
                print(f"Telegram : échec ({e})")
            deja.add(al["cle"])
            try:
                suivi.enregistrer(g, al, confiance(al), maintenant().replace(tzinfo=None))
            except Exception as e:
                print(f"[suivi] alerte non enregistrée ({e})")
            nouvelles += 1
    return nouvelles


def argument(nom, defaut=None):
    if nom in sys.argv:
        try:
            return float(sys.argv[sys.argv.index(nom) + 1])
        except (IndexError, ValueError):
            pass
    return defaut


def main():
    if "--bilan" in sys.argv:
        n = suivi.resoudre(get, lambda ligue: ESPN.format(s=SPORT[ligue], v="summary"))
        print(f"[bilan] {n} alerte(s) résolue(s)")
        jour = suivi.jour_de_match(maintenant().replace(tzinfo=None))
        txt = suivi.bilan(jour)
        print(txt)
        telegram(txt, silencieux=True)
        return
    if "--test-telegram" in sys.argv:
        sans_id = not chat_id_valide(CONFIG.get("telegram_chat_id"))
        txt = "✅ Alertes EDP : la connexion Telegram fonctionne."
        if sans_id:
            c = trouver_chat_id()
            if not c:
                sys.exit(1)
            txt += (f"\n\nTon chat_id : {c}\nAjoute-le dans GitHub : Settings → Secrets and variables → Actions → "
                    "New repository secret, nom TELEGRAM_CHAT_ID.")
        txt += "\n" + cotes.verifier()
        ok = telegram(txt)
        print("OK" if ok else "Échec")
        if not ok:
            sys.exit(1)
        return
    deja, jour = charger_deja()
    if "--une-fois" in sys.argv:
        log(f"Passage de test · {maintenant():%Y-%m-%d %H:%M} (heure de l'Est)")
        n = passage(deja, verbeux=True)
        log(f"{n} alerte(s) envoyée(s).")
        try:
            telegram("🔎 " + "\n".join(JOURNAL)[:3900])
        except Exception as e:
            print(f"Telegram : échec ({e})")
        return
    pause = CONFIG.get("intervalle_sec", 15)
    duree = argument("--duree")              # en secondes (GitHub : une session max. 6 h)
    auto = "--arret-auto" in sys.argv        # s'arrête quand il ne reste plus de matchs
    debut, dernier_check, vides = time.time(), 0.0, 0
    print(f"Surveillance lancée ({', '.join(CONFIG.get('ligues', []))}), toutes les {pause} s. Ctrl+C pour arrêter.")
    while True:
        if maintenant().strftime("%Y-%m-%d") != jour and maintenant().hour >= 5:
            deja, jour = set(), maintenant().strftime("%Y-%m-%d")
        try:
            if passage(deja):
                sauver_deja(deja, jour)
        except Exception as e:
            print(f"Erreur : {e}")
        if duree and time.time() - debut > duree:
            print("Durée maximale atteinte, la prochaine session prend le relais.")
            break
        if auto and time.time() - dernier_check > 600:
            dernier_check = time.time()
            r = matchs_restants()
            vides = vides + 1 if r == 0 else (0 if r else vides)
            print(f"[arrêt auto] matchs restants : {r}")
            if vides >= 2:
                print("Plus de match NCAA dans les prochaines heures : arrêt.")
                break
        time.sleep(CONFIG.get("intervalle_rapide_sec", 8) if PROCHE["vrai"] else pause)


if __name__ == "__main__":
    main()
