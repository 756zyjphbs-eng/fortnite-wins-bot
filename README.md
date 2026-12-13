# 🏆 Fortnite Wins Bot – VVA Gaming Squad

Deze bot post in **#🏆・fortnite-wins**:

- 🎊 **mijlpalen**: felicitatie (met tag) bij 5, 10, 15, 20 … wins dit seizoen
- 📊 **live leaderboard**: wins deze week, eliminaties deze week, records en wins dit seizoen, elk kwartier bijgewerkt
- 👑 **maandag rond 06:00**: de eindstand + speler van de week, die ook de rol **👑 Fortnite speler van de week** krijgt (bij gelijkspel delen ze de titel). De week wisselt om 06:00 zodat late zondag-wins nog meetellen.
- 📜 **records**: meeste wins en eliminaties in één week, en wie het vaakst speler van de week was
- 🏁 **einde seizoen**: eenmalig een afsluiter met podium (top 3) en de records
- 🧹 **opruimen**: mijlpaal- en weekberichten verdwijnen na 7 dagen (het leaderboard blijft altijd staan)
- ⚠️ **storingsmelding** in het modkanaal als de stats 3 checks op rij (~45 min) niet op te halen zijn

Hij draait gratis bij **GitHub Actions**. Je hoeft zelf niets aan of online te hebben.

---

## Eenmalig instellen (± 15 minuten)

### 1. Gratis API-key van Fortnite-API
1. Ga naar **https://dash.fortnite-api.com** en log in (kan met Discord).
2. Open **Account** en kopieer je **API key** (een lange code met streepjes).

### 2. Webhook in Discord
1. Ga in Discord naar **#🏆・fortnite-wins** → tandwiel **Kanaal bewerken**.
2. **Integraties → Webhooks → Nieuwe webhook**.
3. Noem hem `Fortnite Wins` en klik op **Webhook-URL kopiëren**.

> ⚠️ Deel deze URL met niemand: iedereen met de URL kan in het kanaal posten.

### 3. GitHub-repository
1. Maak een gratis account op **github.com** (als je dat nog niet hebt).
2. Klik **New repository**, naam bijv. `fortnite-wins-bot`, kies **Private** → **Create**.
3. Klik **uploading an existing file** en sleep `fortnite_wins.py`, `players.json` en `README.md` erin → **Commit changes**.
4. De workflow (verborgen map) voeg je zo toe:
   **Add file → Create new file**, typ als naam precies
   `.github/workflows/daily.yml`
   en plak de inhoud van het bestand `daily.yml` → **Commit changes**.

### 4. Geheime codes toevoegen
In je repository: **Settings → Secrets and variables → Actions → New repository secret**.

| Name | Secret |
|---|---|
| `FORTNITE_API_KEY` | je key uit stap 1 |
| `DISCORD_WEBHOOK_URL` | je webhook-URL uit stap 2 |
| `DISCORD_ALERT_WEBHOOK` | (optioneel) webhook in het modkanaal voor storingsmeldingen |
| `DISCORD_BOT_TOKEN` | (optioneel) token van de bot *Fortnite Wins*, voor de weekrol |

**Weekrol:** de bot *Fortnite Wins* (Discord Developer Portal) staat op de server met alleen het recht *Rollen beheren*.
Zijn rol moet in *Serverinstellingen → Rollen* **boven** de rol *👑 Fortnite speler van de week* staan.
De bot hoeft nooit online te zijn; zonder token werkt alles behalve het uitdelen van de rol.

### 5. Spelers invullen
Open `players.json` in GitHub → potloodje ✏️ → vul de spelers in:

```json
[
  { "naam": "Yorick", "epic": "JouwEpicNaam", "platform": "epic" },
  { "naam": "Lien",   "epic": "LienEpicNaam", "platform": "epic" }
]
```

- `naam` = hoe de naam in het leaderboard verschijnt
- `discord_id` = (optioneel) Discord-gebruikers-ID, dan wordt de speler getagd bij een win
- `epic` = de Epic-weergavenaam (precies zoals in Fortnite)
- `platform` = `epic` (standaard), of `psn` / `xbl` als iemand alleen een PlayStation- of Xbox-naam heeft

Let op de komma's tussen spelers, en géén komma na de laatste.

### 6. Testen
Ga naar **Actions → Fortnite wins (dagelijks) → Run workflow**.
Binnen een minuut staat het startbericht in Discord. Vanaf nu gaat het elke ochtend vanzelf.

---

## Goed om te weten

- **Stats op privé?** Dan kan de bot ze niet zien. Die speler moet in Fortnite bij
  *Instellingen → Account en privacy* zijn stats op openbaar zetten. De bot meldt het als het misgaat.
- **Nieuwe speler toevoegen** = alleen `players.json` aanpassen. Zijn wins tellen vanaf de volgende dag.
- **Hoe het draait**: één sessie van ~5,5 uur die elk kwartier checkt en zichzelf daarna opnieuw start. Stoppen: Actions → Fortnite wins → ··· → *Disable workflow* (of de lopende run annuleren).
- Het ID van het live-leaderboardbericht staat in `state.json`. Verwijder je dat bericht, dan post de bot vanzelf een nieuw.
- De repository is **openbaar** (dan zijn GitHub Actions onbeperkt gratis). De geheime codes blijven geheim.
- `state.json` maakt de bot zelf aan. Daarin onthoudt hij de stand; niet aankomen.
