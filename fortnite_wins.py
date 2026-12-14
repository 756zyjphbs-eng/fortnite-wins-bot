"""
Fortnite Wins Bot voor VVA Gaming Squad
---------------------------------------
Draait elk kwartier (via GitHub Actions), haalt de Fortnite-stats op van alle
spelers in players.json en post in Discord:
  - mijlpalen: felicitatie (met tag) bij 5, 10, 15 ... wins dit seizoen
  - een LIVE leaderboard (wins deze week, eliminaties deze week, wins dit seizoen):
    1 bericht dat elke run wordt bijgewerkt
  - op maandag: speler van de week (+ rol "👑 Fortnite speler van de week") en records
  - einde seizoen: afsluiter met podium en records
  - opruimen: mijlpaal- en weekberichten verdwijnen na 7 dagen
  - storingsmelding in een modkanaal als de stats een tijd niet op te halen zijn

Nodig (als GitHub Secrets):
  FORTNITE_API_KEY       -> gratis key van https://fortnite-api.com
  DISCORD_WEBHOOK_URL    -> webhook van het kanaal #fortnite-wins
  DISCORD_ALERT_WEBHOOK  -> (optioneel) webhook van een modkanaal voor storingen
  DISCORD_BOT_TOKEN      -> (optioneel) bot-token, alleen om de weekrol te wisselen
"""

import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
PLAYERS_FILE = os.path.join(HERE, "players.json")
STATE_FILE = os.path.join(HERE, "state.json")
API_URL = "https://fortnite-api.com/v2/stats/br/v2"
TOP_N = 10
MEDALS = ["🥇", "🥈", "🥉"]
COLOR_GOLD = 0xF5B700
COLOR_PURPLE = 0x9B59B6
COLOR_RED = 0xE74C3C
COLOR_GREEN = 0x2ECC71
USERNAME = "Fortnite Wins"

# Mijlpalen: aantal wins in het seizoen waarbij een extra felicitatie komt
MILESTONE_STEP = 5   # felicitatie bij 5, 10, 15, 20 ... wins dit seizoen

# Discord-server en de rol die de speler van de week krijgt (rol wordt op naam gezocht)
GUILD_ID = "1541859220042022952"
WEEK_ROLE_MATCH = "speler van de week"

# Na zoveel mislukte runs op rij (1 run = ~15 min) komt er een storingsmelding
ALERT_AFTER_FAILED_RUNS = 3

# Huidig Fortnite-seizoen (pas aan bij een nieuw seizoen).
# Na de einddatum valt de titel vanzelf terug op alleen "Dit seizoen".
SEASON_NAME = "Fortnite Infinite Season 1"
SEASON_START = "2026-12-05"
SEASON_END = "2027-03-03"
# De week wisselt op maandag om 06:00 (niet om middernacht), zodat late zondag-wins
# die Epic pas na 00:00 doorgeeft nog bij de oude week horen.
WEEK_WISSEL_UUR = 6

MAANDEN = ["jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]


def nl_datum(iso):
    d = datetime.strptime(iso, "%Y-%m-%d").date()
    return f"{d.day} {MAANDEN[d.month - 1]} {d.year}"


# ---------------------------------------------------------------- bestanden

def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


# ---------------------------------------------------------------- Fortnite API

def fetch_stats(api_key, epic_name, platform="epic"):
    """Geeft (stats-dict, None) of (None, foutmelding).
    stats: lifetime_wins, season_wins, lifetime_kills, season_kills"""
    out = {}
    for window in ("lifetime", "season"):
        params = urllib.parse.urlencode(
            {"name": epic_name, "accountType": platform, "timeWindow": window}
        )
        req = urllib.request.Request(
            f"{API_URL}?{params}",
            headers={"Authorization": api_key, "User-Agent": "VVA-Fortnite-Wins-Bot"},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                cache_info = f"cache-control={resp.headers.get('Cache-Control')} age={resp.headers.get('Age')}"
                data = json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                return None, "stats staan op privé"
            if e.code == 404:
                return None, "Epic-naam niet gevonden"
            return None, f"API-fout {e.code}"
        except Exception as e:  # netwerk e.d.
            return None, f"verbindingsfout ({e.__class__.__name__})"

        overall = (((data.get("data") or {}).get("stats") or {}).get("all") or {}).get("overall") or {}
        out[f"{window}_wins"] = int(overall.get("wins", 0) or 0)
        out[f"{window}_kills"] = int(overall.get("kills", 0) or 0)
        if window == "lifetime":
            # meetgegevens voor de vertraging (staan in het run-logboek)
            print(f"[meting] {epic_name}: wins={out['lifetime_wins']} kills={out['lifetime_kills']} "
                  f"matches={overall.get('matches')} lastModified={overall.get('lastModified')} {cache_info}")
        time.sleep(1)  # vriendelijk voor de API
    return out, None


# ---------------------------------------------------------------- Discord

def discord_request(url, payload, method="POST"):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "VVA-Fortnite-Wins-Bot"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def post_discord(webhook_url, payload):
    """Post een nieuw bericht en geef het bericht-ID terug."""
    sep = "&" if "?" in webhook_url else "?"
    msg = discord_request(f"{webhook_url}{sep}wait=true", payload, "POST")
    return msg.get("id")


def delete_discord(webhook_url, message_id):
    """Verwijder een eigen bericht. Al weg (404) telt ook als gelukt."""
    base = webhook_url.split("?")[0]
    req = urllib.request.Request(
        f"{base}/messages/{message_id}",
        headers={"User-Agent": "VVA-Fortnite-Wins-Bot"},
        method="DELETE",
    )
    try:
        with urllib.request.urlopen(req, timeout=20):
            return True
    except urllib.error.HTTPError as e:
        return e.code == 404


def edit_discord(webhook_url, message_id, payload):
    """Werk een eerder gepost bericht bij. Geeft False als het bericht weg is."""
    base = webhook_url.split("?")[0]
    try:
        discord_request(f"{base}/messages/{message_id}", payload, "PATCH")
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


# ---------------------------------------------------------------- Discord-bot (alleen voor de rol)

def bot_request(token, method, path):
    req = urllib.request.Request(
        f"https://discord.com/api/v10{path}",
        headers={"Authorization": f"Bot {token}",
                 "User-Agent": "DiscordBot (https://github.com, 1.0) VVA-Fortnite-Wins-Bot",
                 "X-Audit-Log-Reason": "Fortnite speler van de week"},
        method=method,
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}


def wissel_weekrol(token, state, nieuwe_ids):
    """Haalt de rol weg bij de vorige winnaar(s) en geeft hem aan de nieuwe (bij gelijkspel meerdere)."""
    roles = bot_request(token, "GET", f"/guilds/{GUILD_ID}/roles")
    rol = next((r for r in roles if WEEK_ROLE_MATCH in r["name"].lower()), None)
    if not rol:
        print("Rol 'speler van de week' niet gevonden.")
        return False
    oud = state.get("weekrol_houder") or []
    if isinstance(oud, str):
        oud = [oud]
    nieuwe_ids = [i for i in nieuwe_ids if i]
    for oude_id in oud:
        if oude_id not in nieuwe_ids:
            try:
                bot_request(token, "DELETE", f"/guilds/{GUILD_ID}/members/{oude_id}/roles/{rol['id']}")
            except urllib.error.HTTPError as e:
                print(f"Rol weghalen mislukt ({e.code}).")
    for nid in nieuwe_ids:
        bot_request(token, "PUT", f"/guilds/{GUILD_ID}/members/{nid}/roles/{rol['id']}")
    state["weekrol_houder"] = nieuwe_ids
    print("Weekrol gewisseld.")
    return True


# ---------------------------------------------------------------- tekst-hulpjes

def ranking_lines(rows, unit_one, unit_many):
    """rows: lijst van (naam, aantal), al gesorteerd.
    Gelijke stand = gedeelde plek (1, 1, 3 ...). Wie op 0 staat komt samen op één regel."""
    lines, nul = [], []
    plek, vorige = 0, None
    for i, (name, n) in enumerate(rows[:TOP_N]):
        if n <= 0:
            nul.append(name)
            continue
        if n != vorige:
            plek, vorige = i + 1, n
        prefix = MEDALS[plek - 1] if plek <= 3 else f"`{plek}.`"
        unit = unit_one if n == 1 else unit_many
        lines.append(f"{prefix} **{name}** — {n} {unit}")
    if nul:
        namen = [n.replace("\\", "\\\\").replace("_", "\\_").replace("*", "\\*") for n in nul]
        lines.append(f"*Nog geen {unit_many}: {opsomming(namen)}*")
    return "\n".join(lines) if lines else "_Nog niemand op het bord._"


def records_tekst(records):
    regels = []
    ww = records.get("week_wins")
    if ww:
        regels.append(f"📈 Meeste wins in één week: **{ww['naam']}** — {ww['waarde']} (week van {ww['week']})")
    wk = records.get("week_kills")
    if wk:
        regels.append(f"⚔️ Meeste eliminaties in één week: **{wk['naam']}** — {wk['waarde']} (week van {wk['week']})")
    sv = records.get("speler_vd_week") or {}
    if sv:
        naam, n = sorted(sv.items(), key=lambda x: (-x[1], x[0].lower()))[0]
        regels.append(f"👑 Vaakst speler van de week: **{naam}** — {n}×")
    return "\n".join(regels) if regels else "_Nog geen records: de eerste worden maandag gezet._"


def opsomming(items):
    """['A','B','C'] -> 'A, B en C'"""
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " en " + items[-1]


def week_start(today):
    """Maandag van de huidige week (datum-string)."""
    return (today - timedelta(days=today.weekday())).isoformat()


def sort_rows(rows):
    return sorted(rows, key=lambda r: (-r[1], r[0].lower()))


# ---------------------------------------------------------------- hoofdprogramma

def run(state, players, api_key, webhook, dry_run, now_nl, bot_token=""):
    today = now_nl.date()
    this_week = week_start((now_nl - timedelta(hours=WEEK_WISSEL_UUR)).date())
    first_run = not state["players"]
    state.setdefault("eerste_week", this_week)   # die week is onvolledig: telt niet voor records

    def tag(p):
        did = (p.get("discord_id") or "").strip()
        return f"<@{did}>" if did else f"**{p.get('naam') or p['epic']}**"

    new_wins = []        # (speler, aantal)
    milestones = []      # (speler, mijlpaal)
    week_rows, kill_rows, season_rows = [], [], []
    last_week_rows, last_week_kills = [], []
    vorige_week_start = None
    seizoen_voor = []     # (naam, wins) zoals bekend vóór deze run (voor de seizoensafsluiter)
    speler_op_naam = {}
    problems = []

    for p in players:
        name = p.get("naam") or p["epic"]
        stats, err = fetch_stats(api_key, p["epic"], p.get("platform", "epic"))
        if err:
            problems.append((name, err))
            continue

        key = p["epic"].lower()
        prev = state["players"].get(key)
        speler_op_naam[name] = p
        if prev:
            seizoen_voor.append((name, prev.get("season", 0)))
        lifetime, season = stats["lifetime_wins"], stats["season_wins"]
        kills = stats["lifetime_kills"]

        if prev is None:
            # nieuwe speler: nulmeting, nog geen 'nieuwe wins' tellen
            prev = {"lifetime": lifetime, "season": season, "kills": kills,
                    "week_start": this_week, "week_base": lifetime, "week_base_kills": kills}
        else:
            gained = lifetime - prev.get("lifetime", lifetime)
            if gained > 0:
                new_wins.append((p, gained))
            old_season = prev.get("season", season)
            if season > old_season:  # (bij een nieuw seizoen daalt het getal: geen mijlpaal)
                m = (old_season // MILESTONE_STEP + 1) * MILESTONE_STEP
                if m <= season:
                    # meerdere stappen tegelijk (vertraging)? dan alleen de hoogste vieren
                    milestones.append((p, (season // MILESTONE_STEP) * MILESTONE_STEP))
        prev.setdefault("week_base_kills", kills)

        # nieuwe week? eindstand vorige week bewaren en opnieuw beginnen
        if prev.get("week_start") != this_week:
            last_week_rows.append((name, max(0, lifetime - prev.get("week_base", lifetime))))
            last_week_kills.append((name, max(0, kills - prev.get("week_base_kills", kills))))
            vorige_week_start = prev.get("week_start")
            prev["week_start"] = this_week
            prev["week_base"] = lifetime
            prev["week_base_kills"] = kills

        prev.update({"lifetime": lifetime, "season": season, "kills": kills, "naam": name})
        state["players"][key] = prev

        week_rows.append((name, max(0, lifetime - prev["week_base"])))
        kill_rows.append((name, max(0, kills - prev["week_base_kills"])))
        season_rows.append((name, season))

    week_rows, kill_rows, season_rows = map(sort_rows, (week_rows, kill_rows, season_rows))
    last_week_rows, last_week_kills = sort_rows(last_week_rows), sort_rows(last_week_kills)
    seizoen_voor = sort_rows(seizoen_voor)
    records = state.setdefault("records", {})

    def send(payload):
        payload = {k: v for k, v in payload.items() if v is not None}
        payload.setdefault("username", USERNAME)
        if dry_run:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
            return "dry-run"
        return post_discord(webhook, payload)

    def pings(spelers):
        ids = [s.get("discord_id") for s in spelers if (s.get("discord_id") or "").strip()]
        return ids

    # ---------- 0) opruimen: meldingen van eerdere dagen, weekeindstand na 7 dagen
    bewaren = []
    for b in state.get("berichten", []):
        datum = datetime.strptime(b["datum"], "%Y-%m-%d").date()
        te_oud = (b["soort"] == "win" and datum < today) or \
                 (b["soort"] in ("week", "mijlpaal") and (today - datum).days >= 7)
        if te_oud:
            if dry_run:
                print(f"[dry-run] zou verwijderen: {b}")
                continue
            if delete_discord(webhook, b["id"]):
                print(f"Oud bericht verwijderd ({b['soort']}, {b['datum']}).")
                continue
        bewaren.append(b)
    berichten = bewaren

    # ---------- 1) mijlpalen (5, 10, 15 ... wins dit seizoen)
    if milestones and not first_run:
        regels = [f"🎊 {tag(p)} heeft al **{m} Victory Royales** dit seizoen!" for p, m in milestones]
        ids = pings([p for p, _ in milestones])
        mid = send({
            "content": " ".join(f"<@{i}>" for i in ids) if ids else None,
            "allowed_mentions": {"users": ids},
            "embeds": [{"title": "🎊 Mijlpaal!", "description": "\n".join(regels), "color": COLOR_GREEN}],
        })
        if mid:
            berichten.append({"id": mid, "soort": "mijlpaal", "datum": today.isoformat()})
        print("Mijlpaal gepost.")

    # ---------- 2) maandag: eindstand vorige week, records en de weekrol (1x per week)
    if last_week_rows and any(n > 0 for _, n in last_week_rows) and state.get("weekbericht_voor") != this_week:
        state["weekbericht_voor"] = this_week
        top = last_week_rows[0][1]
        winnaars = [n for n, w in last_week_rows if w == top]      # gelijkspel = gedeelde titel
        week_label = nl_datum(vorige_week_start) if vorige_week_start else "vorige week"

        # records bijwerken
        nieuwe_records = []
        volledige_week = vorige_week_start != state.get("eerste_week")
        if volledige_week and top > records.get("week_wins", {}).get("waarde", 0):
            records["week_wins"] = {"naam": opsomming(winnaars), "waarde": top, "week": week_label}
            nieuwe_records.append(f"📈 Nieuw record: **{opsomming(winnaars)}** met {top} wins in één week!")
        if volledige_week and last_week_kills and last_week_kills[0][1] > records.get("week_kills", {}).get("waarde", 0):
            kn, kv = last_week_kills[0]
            records["week_kills"] = {"naam": kn, "waarde": kv, "week": week_label}
            nieuwe_records.append(f"⚔️ Nieuw record: **{kn}** met {kv} eliminaties in één week!")
        tellers = records.setdefault("speler_vd_week", {})
        for w in winnaars:
            tellers[w] = tellers.get(w, 0) + 1

        # rol wisselen
        winnaar_ids = [(speler_op_naam.get(w, {}).get("discord_id") or "").strip() for w in winnaars]
        winnaar_ids = [i for i in winnaar_ids if i]
        rol_tekst = ""
        if bot_token and not dry_run:
            try:
                if wissel_weekrol(bot_token, state, winnaar_ids):
                    rol_tekst = "\nDe rol **👑 Fortnite speler van de week** is deze week binnen!"
            except Exception as e:
                print(f"Weekrol wisselen mislukt: {e}")
        def naam_tag(w):
            did = (speler_op_naam.get(w, {}).get("discord_id") or "").strip()
            return f"<@{did}>" if did else f"**{w}**"

        mid = send({
            "content": " ".join(f"<@{i}>" for i in winnaar_ids) or None,
            "allowed_mentions": {"users": winnaar_ids},
            "embeds": [{
                "title": "👑 Fortnite speler van de week" if len(winnaars) == 1 else "👑 Fortnite spelers van de week",
                "description": f"{opsomming([naam_tag(w) for w in winnaars])} met {top} win{'s' if top != 1 else ''}! 🎉{rol_tekst}\n\n"
                + ranking_lines(last_week_rows, "win", "wins")
                + ("\n\n" + "\n".join(nieuwe_records) if nieuwe_records else ""),
                "color": COLOR_GOLD,
            }],
        })
        if mid:
            berichten.append({"id": mid, "soort": "week", "datum": today.isoformat()})
        print("Weekeindstand gepost.")

    # ---------- 3) seizoensafsluiter (1x, eerste run na de einddatum)
    if today.isoformat() > SEASON_END and state.get("seizoen_afgesloten") != SEASON_NAME:
        if seizoen_voor and seizoen_voor[0][1] > 0:
            podium = []
            for i, (n, w) in enumerate(seizoen_voor[:3]):
                p_ = speler_op_naam.get(n, {})
                t = f"<@{p_['discord_id']}>" if (p_.get("discord_id") or "").strip() else f"**{n}**"
                podium.append(f"{MEDALS[i]} {t} — {w} win{'s' if w != 1 else ''}")
            ids = [speler_op_naam.get(n, {}).get("discord_id") for n, _ in seizoen_voor[:3]]
            ids = [i for i in ids if i]
            mid = send({
                "content": " ".join(f"<@{i}>" for i in ids) or None,
                "allowed_mentions": {"users": ids},
                "embeds": [{
                    "title": f"🏁 Einde van {SEASON_NAME}",
                    "description": f"📆 {nl_datum(SEASON_START)} t/m {nl_datum(SEASON_END)}\n\n**Podium van het seizoen**\n"
                    + "\n".join(podium) + "\n\n**📜 Records**\n" + records_tekst(records)
                    + "\n\nBedankt voor een mooi seizoen! Het leaderboard begint nu opnieuw 🚀",
                    "color": COLOR_GOLD,
                }],
            })
            print("Seizoensafsluiter gepost.")
        state["seizoen_afgesloten"] = SEASON_NAME

    # ---------- 4) live leaderboard: 1 bericht dat steeds wordt bijgewerkt
    if SEASON_START <= today.isoformat() <= SEASON_END:
        season_title = f"🌍 Dit seizoen – {SEASON_NAME}"
        season_intro = f"📆 {nl_datum(SEASON_START)} t/m {nl_datum(SEASON_END)}\n\n"
    else:
        season_title, season_intro = "🌍 Dit seizoen", ""

    volgende = int((now_nl + timedelta(minutes=15)).timestamp())  # Discord toont dit in ieders eigen tijd
    board = [
        {
            "title": "🏆 Live leaderboard",
            "description": (
                "Dit bericht wordt elk kwartier automatisch bijgewerkt.\n"
                f"🔄 Volgende update: <t:{volgende}:t> (<t:{volgende}:R>)\n"
                "_Wins verschijnen meestal binnen een uur, zodra Epic de stats bijwerkt._"
            ),
            "color": COLOR_GOLD,
        },
        {
            "title": season_title,
            "description": season_intro + ranking_lines(season_rows, "win", "wins"),
            "color": COLOR_GOLD,
        },
        {"title": "📅 Wins deze week", "description": ranking_lines(week_rows, "win", "wins"), "color": COLOR_PURPLE},
        {"title": "⚔️ Eliminaties deze week", "description": ranking_lines(kill_rows, "eliminatie", "eliminaties"), "color": COLOR_PURPLE},
        {"title": "📜 Records", "description": records_tekst(records), "color": COLOR_PURPLE},
    ]
    if problems:
        board.append({
            "title": "⚠️ Kon niet ophalen",
            "description": "\n".join(f"• **{n}**: {m}" for n, m in problems)
            + "\n\n_Stats op privé? Zet in Fortnite bij Instellingen → Account en privacy "
              "je stats/ranglijst op openbaar._",
            "color": COLOR_RED,
        })
    board[-1]["footer"] = {"text": f"Bijgewerkt om {now_nl.strftime('%H:%M')} op {today.strftime('%d-%m-%Y')} • VVA Gaming Squad"}
    board_payload = {"username": USERNAME, "embeds": board}

    # alle spelers mislukt = storing (bijv. API-key verlopen of API plat)
    all_failed = bool(players) and len(problems) == len(players)

    board_id = state.get("leaderboard_bericht_id")
    if all_failed:
        print("Geen stats opgehaald: leaderboard blijft op de laatste stand staan.")
    elif dry_run:
        print(json.dumps(board_payload, indent=2, ensure_ascii=False))
    elif board_id and edit_discord(webhook, board_id, board_payload):
        print("Live leaderboard bijgewerkt.")
    else:
        state["leaderboard_bericht_id"] = post_discord(webhook, board_payload)
        print("Nieuw live leaderboard gepost.")

    state["berichten"] = berichten
    state.pop("laatste_leaderboard", None)
    state.pop("vorige_week", None)

    return all_failed, (problems[0][1] if problems else "")


def handle_alert(state, alert_webhook, failed, reden, dry_run):
    """Storingsmelding na een aantal mislukte runs op rij, en een 'hersteld'-melding."""
    count = state.get("storing_teller", 0)
    if failed:
        count += 1
        state["storing_teller"] = count
        if count == ALERT_AFTER_FAILED_RUNS and not state.get("storing_gemeld"):
            payload = {"username": "Fortnite Wins – storing", "embeds": [{
                "title": "⚠️ Fortnite Wins Bot werkt niet",
                "description": f"De laatste {count} checks zijn mislukt.\nReden: `{reden[:300]}`\n\n"
                               "Mogelijke oorzaken: API-key verlopen, Fortnite-API plat, of Discord-webhook verwijderd.",
                "color": COLOR_RED,
            }]}
            if alert_webhook and not dry_run:
                try:
                    post_discord(alert_webhook, payload)
                except Exception:
                    pass
            state["storing_gemeld"] = True
            print("Storingsmelding verstuurd.")
    else:
        if state.get("storing_gemeld") and alert_webhook and not dry_run:
            try:
                post_discord(alert_webhook, {"username": "Fortnite Wins – storing", "embeds": [{
                    "title": "✅ Fortnite Wins Bot werkt weer", "color": COLOR_GREEN,
                    "description": "De stats worden weer opgehaald.",
                }]})
            except Exception:
                pass
        state["storing_teller"] = 0
        state["storing_gemeld"] = False


def main():
    api_key = os.environ.get("FORTNITE_API_KEY", "").strip()
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    alert_webhook = os.environ.get("DISCORD_ALERT_WEBHOOK", "").strip()
    bot_token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    dry_run = os.environ.get("DRY_RUN") == "1"
    if not api_key or (not webhook and not dry_run):
        sys.exit("FORTNITE_API_KEY en/of DISCORD_WEBHOOK_URL ontbreekt.")

    players = load_json(PLAYERS_FILE, [])
    state = load_json(STATE_FILE, {"players": {}})
    state.setdefault("players", {})
    now_nl = datetime.now(ZoneInfo("Europe/Amsterdam"))

    try:
        failed, reden = run(state, players, api_key, webhook, dry_run, now_nl, bot_token)
    except Exception as e:
        traceback.print_exc()
        failed, reden = True, f"{e.__class__.__name__}: {e}"

    handle_alert(state, alert_webhook, failed, reden, dry_run)
    save_json(STATE_FILE, state)
    if failed:
        print(f"Run mislukt: {reden}")


if __name__ == "__main__":
    main()
