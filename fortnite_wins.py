"""
Fortnite Wins Bot voor VVA Gaming Squad
---------------------------------------
Draait elk kwartier (via GitHub Actions), haalt de Fortnite-stats op van alle
spelers in players.json en post in Discord:
  - nieuwe Victory Royales (squad-wins in 1 bericht, winnaars worden getagd)
  - mijlpalen (5e, 10e, 25e ... win van het seizoen)
  - een LIVE leaderboard (wins deze week, eliminaties deze week, wins dit seizoen):
    1 bericht dat elke run wordt bijgewerkt
  - op maandag: apart bericht met de eindstand en speler van vorige week
  - opruimen: win- en mijlpaalmeldingen verdwijnen na middernacht,
    de weekeindstand na 7 dagen
  - storingsmelding in een modkanaal als de stats een tijd niet op te halen zijn

Nodig (als GitHub Secrets):
  FORTNITE_API_KEY       -> gratis key van https://fortnite-api.com
  DISCORD_WEBHOOK_URL    -> webhook van het kanaal #fortnite-wins
  DISCORD_ALERT_WEBHOOK  -> (optioneel) webhook van een modkanaal voor storingen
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
MILESTONES = [5, 10, 25, 50, 75, 100, 150, 200, 300, 500]

# Na zoveel mislukte runs op rij (1 run = ~5 min) komt er een storingsmelding
ALERT_AFTER_FAILED_RUNS = 3

# Huidig Fortnite-seizoen (pas aan bij een nieuw seizoen).
# Na de einddatum valt de titel vanzelf terug op alleen "Dit seizoen".
SEASON_NAME = "Fortnite Infinite Season 1"
SEASON_START = "2026-12-05"
SEASON_END = "2027-03-03"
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


# ---------------------------------------------------------------- tekst-hulpjes

def ranking_lines(rows, unit_one, unit_many):
    """rows: lijst van (naam, aantal), al gesorteerd."""
    lines = []
    for i, (name, n) in enumerate(rows[:TOP_N]):
        prefix = MEDALS[i] if i < 3 else f"`{i + 1}.`"
        unit = unit_one if n == 1 else unit_many
        lines.append(f"{prefix} **{name}** — {n} {unit}")
    return "\n".join(lines) if lines else "_Nog niemand op het bord._"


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

def run(state, players, api_key, webhook, dry_run, now_nl):
    today = now_nl.date()
    this_week = week_start(today)
    first_run = not state["players"]

    def tag(p):
        did = (p.get("discord_id") or "").strip()
        return f"<@{did}>" if did else f"**{p.get('naam') or p['epic']}**"

    new_wins = []        # (speler, aantal)
    milestones = []      # (speler, mijlpaal)
    week_rows, kill_rows, season_rows = [], [], []
    last_week_rows = []
    problems = []

    for p in players:
        name = p.get("naam") or p["epic"]
        stats, err = fetch_stats(api_key, p["epic"], p.get("platform", "epic"))
        if err:
            problems.append((name, err))
            continue

        key = p["epic"].lower()
        prev = state["players"].get(key)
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
                for m in MILESTONES:
                    if old_season < m <= season:
                        milestones.append((p, m))
        prev.setdefault("week_base_kills", kills)

        # nieuwe week? eindstand vorige week bewaren en opnieuw beginnen
        if prev.get("week_start") != this_week:
            last_week_rows.append((name, max(0, lifetime - prev.get("week_base", lifetime))))
            prev["week_start"] = this_week
            prev["week_base"] = lifetime
            prev["week_base_kills"] = kills

        prev.update({"lifetime": lifetime, "season": season, "kills": kills, "naam": name})
        state["players"][key] = prev

        week_rows.append((name, max(0, lifetime - prev["week_base"])))
        kill_rows.append((name, max(0, kills - prev["week_base_kills"])))
        season_rows.append((name, season))

    week_rows, kill_rows, season_rows = map(sort_rows, (week_rows, kill_rows, season_rows))
    last_week_rows = sort_rows(last_week_rows)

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
        te_oud = (b["soort"] in ("win", "mijlpaal") and datum < today) or \
                 (b["soort"] == "week" and (today - datum).days >= 7)
        if te_oud:
            if dry_run:
                print(f"[dry-run] zou verwijderen: {b}")
                continue
            if delete_discord(webhook, b["id"]):
                print(f"Oud bericht verwijderd ({b['soort']}, {b['datum']}).")
                continue
        bewaren.append(b)
    berichten = bewaren

    # ---------- 1) nieuwe wins (squad-wins samen in 1 bericht, winnaars getagd)
    if new_wins and not first_run:
        spelers = [p for p, _ in new_wins]
        if len(new_wins) > 1 and all(k == 1 for _, k in new_wins):
            tekst = f"🎉 {opsomming([tag(p) for p in spelers])} wonnen samen een **Victory Royale**!"
        else:
            tekst = "\n".join(
                f"🎉 {tag(p)} heeft {'een' if k == 1 else k} **Victory Royale{'s' if k > 1 else ''}** gehaald!"
                for p, k in new_wins
            )
        ids = pings(spelers)
        mid = send({
            "content": " ".join(f"<@{i}>" for i in ids) if ids else None,
            "allowed_mentions": {"users": ids},
            "embeds": [{"title": "🏆 Victory Royale!", "description": tekst, "color": COLOR_GOLD}],
        })
        if mid:
            berichten.append({"id": mid, "soort": "win", "datum": today.isoformat()})
        print("Winmelding gepost.")

    # ---------- 2) mijlpalen
    if milestones and not first_run:
        regels = [f"🎊 {tag(p)} heeft de **{m}e win** van dit seizoen binnen!" for p, m in milestones]
        ids = pings([p for p, _ in milestones])
        mid = send({
            "content": " ".join(f"<@{i}>" for i in ids) if ids else None,
            "allowed_mentions": {"users": ids},
            "embeds": [{"title": "🎊 Mijlpaal!", "description": "\n".join(regels), "color": COLOR_GREEN}],
        })
        if mid:
            berichten.append({"id": mid, "soort": "mijlpaal", "datum": today.isoformat()})
        print("Mijlpaal gepost.")

    # ---------- 3) maandag: eindstand vorige week (eenmalig)
    if last_week_rows and any(n > 0 for _, n in last_week_rows):
        winner, top = last_week_rows[0]
        mid = send({"embeds": [{
            "title": "👑 Eindstand vorige week",
            "description": f"Speler van de week: **{winner}** met {top} win{'s' if top != 1 else ''}! 🎉\n\n"
            + ranking_lines(last_week_rows, "win", "wins"),
            "color": COLOR_GOLD,
        }]})
        if mid:
            berichten.append({"id": mid, "soort": "week", "datum": today.isoformat()})
        print("Weekeindstand gepost.")

    # ---------- 4) live leaderboard: 1 bericht dat steeds wordt bijgewerkt
    if SEASON_START <= today.isoformat() <= SEASON_END:
        season_title = f"🌍 Dit seizoen – {SEASON_NAME}"
        season_intro = f"📆 {nl_datum(SEASON_START)} t/m {nl_datum(SEASON_END)}\n\n"
    else:
        season_title, season_intro = "🌍 Dit seizoen", ""

    board = [
        {
            "title": "🏆 Live leaderboard",
            "description": (
                "Dit bericht wordt elk kwartier automatisch bijgewerkt.\n"
                "Een **Victory Royale** gehaald? Wins verschijnen meestal binnen een uur, "
                "zodra Epic de stats bijwerkt 🎉"
            ),
            "color": COLOR_GOLD,
        },
        {"title": "📅 Wins deze week", "description": ranking_lines(week_rows, "win", "wins"), "color": COLOR_PURPLE},
        {"title": "⚔️ Eliminaties deze week", "description": ranking_lines(kill_rows, "eliminatie", "eliminaties"), "color": COLOR_PURPLE},
        {
            "title": season_title,
            "description": season_intro + ranking_lines(season_rows, "win", "wins"),
            "color": COLOR_PURPLE,
            "footer": {"text": f"Bijgewerkt om {now_nl.strftime('%H:%M')} op {today.strftime('%d-%m-%Y')} • VVA Gaming Squad"},
        },
    ]
    if problems:
        board.append({
            "title": "⚠️ Kon niet ophalen",
            "description": "\n".join(f"• **{n}**: {m}" for n, m in problems)
            + "\n\n_Stats op privé? Zet in Fortnite bij Instellingen → Account en privacy "
              "je stats/ranglijst op openbaar._",
            "color": COLOR_RED,
        })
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
    dry_run = os.environ.get("DRY_RUN") == "1"
    if not api_key or (not webhook and not dry_run):
        sys.exit("FORTNITE_API_KEY en/of DISCORD_WEBHOOK_URL ontbreekt.")

    players = load_json(PLAYERS_FILE, [])
    state = load_json(STATE_FILE, {"players": {}})
    state.setdefault("players", {})
    now_nl = datetime.now(ZoneInfo("Europe/Amsterdam"))

    try:
        failed, reden = run(state, players, api_key, webhook, dry_run, now_nl)
    except Exception as e:
        traceback.print_exc()
        failed, reden = True, f"{e.__class__.__name__}: {e}"

    handle_alert(state, alert_webhook, failed, reden, dry_run)
    save_json(STATE_FILE, state)
    if failed:
        print(f"Run mislukt: {reden}")


if __name__ == "__main__":
    main()
