# 🏆 Fortnite Wins Bot – VVA Gaming Squad

Elke ochtend (rond 09:00) post deze bot in **#🏆・fortnite-wins**:

- 🎉 wie er sinds gisteren een **Victory Royale** heeft gehaald
- 📅 het **leaderboard van deze week** (op maandag ook de eindstand + speler van de week 👑)
- 🌍 het **leaderboard van dit seizoen**

Hij draait gratis bij **GitHub Actions**. Je hoeft zelf niets aan of online te hebben.

---

## Spelers toevoegen
Open `players.json` → potloodje ✏️ → voeg een regel toe:

```json
[
  { "naam": "Yorick", "epic": "JouwEpicNaam", "platform": "epic" },
  { "naam": "Lien",   "epic": "LienEpicNaam", "platform": "epic" }
]
```

- `naam` = hoe de naam in Discord verschijnt
- `epic` = de Epic-weergavenaam (precies zoals in Fortnite)
- `platform` = `epic` (standaard), of `psn` / `xbl`

Let op de komma's tussen spelers, en géén komma na de laatste.

## Handmatig draaien
**Actions → Fortnite wins (dagelijks) → Run workflow**.

## Goed om te weten
- **Stats op privé?** Dan kan de bot ze niet zien. Die speler moet in Fortnite bij *Instellingen → Account en privacy* zijn stats op openbaar zetten.
- Geheimen staan in **Settings → Secrets and variables → Actions**: `FORTNITE_API_KEY` en `DISCORD_WEBHOOK_URL`.
- **Tijdstip**: `cron: "13 8 * * *"` in `daily.yml` (UTC: 09:13 winter, 10:13 zomer).
- `state.json` maakt de bot zelf aan; niet aankomen.
