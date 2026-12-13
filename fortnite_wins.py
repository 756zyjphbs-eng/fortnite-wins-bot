"""
Fortnite Wins Bot voor VVA Gaming Squad
---------------------------------------
Draait elke 5 minuten (via GitHub Actions), haalt de Fortnite-stats op van alle
spelers in players.json en post in Discord:
  - elke 5 min: wie er sinds de vorige check een Victory Royale heeft gehaald
    (alleen als er nieuwe wins zijn)
  - 1x per dag (vanaf LEADERBOARD_HOUR): leaderboard van deze week en dit seizoen,
    op maandag ook de eindstand van vorige week

Nodig (als GitHub Secrets):
  FORTNITE_API_KEY     -> gratis key van https://fortnite-api.com
  DISCORD_WEBHOOK_URL  -> webhook van het kanaal #fortnite-wins
"""

import json
import os
import sys
import time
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
LEADERBOARD_HOUR = 9   # vanaf dit uur (NL-tijd) komt het dagelijkse leaderboard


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
    """Geeft (lifetime_wins, season_wins, None) of (None, None, foutmelding)."""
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
                data = json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                return None, None, "stats staan op privé"
            if e.code == 404:
                return None, None, "Epic-naam niet gevonden"
            return None, None, f"API-fout {e.code}"
        except Exception as e:  # netwerk e.d.
            return None, None, f"verbindingsfout ({e.__class__.__name__})"

        overall = (((data.get("data") or {}).get("stats") or {}).get("all") or {}).get("overall")
        out[window] = int(overall.get("wins", 0)) if overall else 0
        time.sleep(1)  # vriendelijk voor de API
    return out["lifetime"], out["season"], None


# ---------------------------------------------------------------- Discord

def post_discord(webhook_url, payload):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "VVA-Fortnite-Wins-Bot"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.status


def ranking_lines(rows, unit_one, unit_many):
    """rows: lijst van (naam, aantal), al gesorteerd."""
    lines = []
    for i, (name, n) in enumerate(rows[:TOP_N]):
        prefix = MEDALS[i] if i < 3 else f"`{i + 1}.`"
        unit = unit_one if n == 1 else unit_many
        lines.append(f"{prefix} **{name}** — {n} {unit}")
    return "\n".join(lines) if lines else "_Nog niemand op het bord._"


def week_start(today):
    """Maandag van de huidige week (datum-string)."""
    return (today - timedelta(days=today.weekday())).isoformat()


# ---------------------------------------------------------------- hoofdprogramma

def main():
    api_key = os.environ.get("FORTNITE_API_KEY", "").strip()
    webhook = os.environ.get("DISCORD_WEBHOOK_URL", "").strip()
    dry_run = os.environ.get("DRY_RUN") == "1"
    force_board = os.environ.get("FORCE_LEADERBOARD") == "1"
    if not api_key or (not webhook and not dry_run):
        sys.exit("FORTNITE_API_KEY en/of DISCORD_WEBHOOK_URL ontbreekt.")

    players = load_json(PLAYERS_FILE, [])
    state = load_json(STATE_FILE, {"players": {}})
    state.setdefault("players", {})

    now_nl = datetime.now(ZoneInfo("Europe/Amsterdam"))
    today = now_nl.date()
    this_week = week_start(today)
    first_run = not state["players"]

    new_wins = []      # (naam, aantal nieuwe wins)
    week_rows = []     # (naam, wins deze week)
    season_rows = []   # (naam, wins dit seizoen)
    problems = []      # (naam, melding)
    last_week_rows = []  # (naam, wins vorige week) -> alleen op de eerste run van een nieuwe week

    for p in players:
        name = p.get("naam") or p["epic"]
        epic = p["epic"]
        platform = p.get("platform", "epic")
        lifetime, season, err = fetch_stats(api_key, epic, platform)
        if err:
            problems.append((name, err))
            continue

        key = epic.lower()
        prev = state["players"].get(key)

        if prev is None:
            # nieuwe speler: nulmeting, nog geen 'nieuwe wins' tellen
            prev = {"lifetime": lifetime, "week_start": this_week, "week_base": lifetime}
        else:
            gained = lifetime - prev.get("lifetime", lifetime)
            if gained > 0:
                new_wins.append((name, gained))

        # nieuwe week? eindstand vorige week bewaren en opnieuw beginnen
        if prev.get("week_start") != this_week:
            last_week_rows.append((name, max(0, lifetime - prev.get("week_base", lifetime))))
            prev["week_start"] = this_week
            prev["week_base"] = lifetime

        prev["lifetime"] = lifetime
        prev["season"] = season
        prev["naam"] = name
        state["players"][key] = prev

        week_rows.append((name, max(0, lifetime - prev["week_base"])))
        season_rows.append((name, season))

    week_rows.sort(key=lambda r: (-r[1], r[0].lower()))
    season_rows.sort(key=lambda r: (-r[1], r[0].lower()))
    new_wins.sort(key=lambda r: (-r[1], r[0].lower()))
    last_week_rows.sort(key=lambda r: (-r[1], r[0].lower()))

    # eindstand vorige week bewaren tot het dagelijkse leaderboard
    if last_week_rows:
        state["vorige_week"] = last_week_rows
    last_week_rows = state.get("vorige_week") or []

    post_board = first_run or force_board or (
        state.get("laatste_leaderboard") != today.isoformat()
        and now_nl.hour >= LEADERBOARD_HOUR
    )

    # ---------- bericht opbouwen
    embeds = []
    if first_run:
        embeds.append({
            "title": "🏆 Fortnite Wins Bot is gestart!",
            "description": (
                "Vanaf nu meld ik hier binnen een paar minuten wie er een **Victory Royale** "
                "heeft gehaald, en elke ochtend om 9 uur komt het leaderboard "
                "van de week en het seizoen."
            ),
            "color": COLOR_GOLD,
        })
    elif new_wins:
        lines = [
            f"🎉 **{n}** heeft {'een' if k == 1 else k} Victory Royale{'s' if k > 1 else ''} gehaald!"
            for n, k in new_wins
        ]
        embeds.append({
            "title": "🏆 Victory Royale!",
            "description": "\n".join(lines),
            "color": COLOR_GOLD,
        })

    if post_board and last_week_rows and any(n > 0 for _, n in last_week_rows):
        winner, top = last_week_rows[0]
        embeds.append({
            "title": "👑 Eindstand vorige week",
            "description": f"Speler van de week: **{winner}** met {top} win{'s' if top != 1 else ''}! 🎉\n\n"
            + ranking_lines(last_week_rows, "win", "wins"),
            "color": COLOR_GOLD,
        })

    if post_board:
        embeds.append({
            "title": "📅 Leaderboard deze week",
            "description": ranking_lines(week_rows, "win", "wins"),
            "color": COLOR_PURPLE,
        })
        embeds.append({
            "title": "🌍 Leaderboard dit seizoen",
            "description": ranking_lines(season_rows, "win", "wins"),
            "color": COLOR_PURPLE,
            "footer": {"text": f"Bijgewerkt op {today.strftime('%d-%m-%Y')} • VVA Gaming Squad"},
        })

    # problemen alleen bij het dagelijkse leaderboard melden (anders elk uur spam)
    if problems and post_board:
        embeds.append({
            "title": "⚠️ Kon niet ophalen",
            "description": "\n".join(f"• **{n}**: {m}" for n, m in problems)
            + "\n\n_Stats op privé? Zet in Fortnite bij Instellingen → Account en privacy "
              "je stats/ranglijst op openbaar._",
            "color": 0xE74C3C,
        })

    if embeds:
        payload = {"username": "Fortnite Wins", "embeds": embeds[:10]}
        if dry_run:
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            post_discord(webhook, payload)
            print("Bericht gepost in Discord.")
    else:
        print("Geen nieuwe wins, niets gepost.")

    if post_board:
        state["laatste_leaderboard"] = today.isoformat()
        state.pop("vorige_week", None)
    save_json(STATE_FILE, state)


if __name__ == "__main__":
    main()
