# 🏏 IPL Conman Dashboard

A Streamlit dashboard that finds the **most overpaid underperformer** of every IPL 2026 match. Auto-detects today's date, supports multi-match days, and is one click away from deployment on Render.

**Formula** (from your knowledge base):

```
Conman Score = 100 × (
    0.45 × salary_norm
  + 0.30 × underperformance_norm
  + 0.25 × negative_impact_norm
)
```

The player with the highest Conman Score gets the unwanted title.

---

## 📁 What's in this repo

```
ipl-conman-dashboard/
├── app.py                    # Streamlit dashboard (entry point)
├── scoring.py                # Scoring engine — production / impact / conman
├── fetcher.py                # Live ESPN scrape + bundled-data fallback
├── data/
│   ├── matches.json          # Pre-loaded match data (Apr 8, 9, 11, 25)
│   └── salaries.csv          # IPL 2026 player salary master
├── requirements.txt          # Pinned Python deps
├── render.yaml               # Render Blueprint (one-click deploy)
├── Procfile                  # Fallback start command
├── runtime.txt               # Python version pin
├── .streamlit/config.toml    # Theme + server settings
└── .gitignore
```

---

## 🚀 Deploy to Render — the 5-minute path

### Option A: One-click Blueprint (recommended)

1. **Put the code on GitHub.** Create a new repo, then:
   ```bash
   cd ipl-conman-dashboard
   git init
   git add .
   git commit -m "initial commit"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/ipl-conman-dashboard.git
   git push -u origin main
   ```

2. **Sign in** at <https://render.com> with your GitHub account.

3. Click **New ▸ Blueprint**.

4. Pick the repo you just pushed. Render reads `render.yaml`, sees the web service, and offers to deploy it.

5. Click **Apply**. Wait ~3 minutes for the build.

6. Render gives you a URL like `https://ipl-conman-dashboard.onrender.com`. Open it.

That's it. Your dashboard is live.

### Option B: Manual web service

If you don't want the Blueprint flow:

1. New ▸ Web Service ▸ pick your repo.
2. Set:
   - **Runtime**: Python 3
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: copy from `Procfile`
3. Deploy.

---

## 💻 Run locally (Anaconda or anywhere)

```bash
# 1. Create environment
conda create -n ipl-dashboard python=3.11 -y
conda activate ipl-dashboard

# 2. Install
pip install -r requirements.txt

# 3. Run
streamlit run app.py
```

The browser opens at <http://localhost:8501>.

---

## 🔄 How the auto-fetch works

1. **You pick a date** in the sidebar (defaults to today).
2. The app calls `fetcher.get_matches_for_date(date)`.
3. If "Try live fetch first" is on, it scrapes ESPN Cricinfo's IPL fixtures + scorecard pages.
4. **If ESPN blocks the request** (HTTP 403 — common from cloud IPs like Render), the app falls back to `data/matches.json`.
5. Every player in the scorecard is matched against `data/salaries.csv` for their auction price.
6. The scoring engine ranks them and the worst (highest Conman Score) is the day's winner.

### "Live fetch is failing on Render — what do I do?"

This is **expected behaviour**. ESPN Cricinfo aggressively blocks data-center IPs. Three fixes, in increasing effort:

1. **Use the bundled data.** It already covers Apr 8, 9, 11, 25. The dashboard will work for these dates out of the box.
2. **Update bundled data daily** — see "Adding a new match" below. Push to GitHub, Render auto-redeploys.
3. **Use a paid feed.** RapidAPI's [Cricbuzz Cricket](https://rapidapi.com/cricketapilive/api/cricbuzz-cricket) is ~$10/mo and gives you JSON directly. Swap the implementation in `fetcher.py`.

---

## ➕ Adding a new match date

Edit `data/matches.json`. Each top-level key is an ISO date and the value is a **list of matches** (so double-headers work):

```json
{
  "2026-04-26": [
    {
      "title": "Mumbai Indians vs Royal Challengers Bengaluru",
      "venue": "Wankhede Stadium, Mumbai",
      "result": "MI won by 5 wickets",
      "players": [
        {
          "player": "Rohit Sharma", "team": "MI", "role": "batter",
          "salary_inr_crore": 16.0,
          "runs": 67, "balls_faced": 38, "fours": 8, "sixes": 3,
          "wickets": 0, "dot_balls": 0, "runs_conceded": 0,
          "balls_bowled": 0, "wides": 0, "no_balls": 0, "maidens": 0,
          "commentary_text": "fast start clutch"
        }
        // … add every player from both XIs
      ]
    }
  ]
}
```

**Required fields per player:**
`player`, `team`, `role` (`batter` / `wk` / `bowler` / `all_rounder`), `salary_inr_crore`, `runs`, `balls_faced`, `fours`, `sixes`, `wickets`, `dot_balls`, `runs_conceded`, `balls_bowled`, `wides`, `no_balls`, `maidens`, `commentary_text`.

After editing, commit and push:

```bash
git add data/matches.json
git commit -m "add 2026-04-26 match"
git push
```

Render redeploys automatically (because `autoDeploy: true` in `render.yaml`).

---

## 🎯 Commentary phrases the scorer understands

Edit these in `scoring.py` to tune impact:

**Positive** (the higher the value, the bigger the bonus):
`turning point`, `massive wicket`, `huge over`, `excellent spell`, `breaks the partnership`, `timely boundary`, `swings the game`, `clutch`, `rescued the chase`, `match-winning`, `fighting knock`, `fast start`, `record chase`, `century`, `fifty`, `useful spell`, `useful finish`, `explosive start`, `picked wickets`, `big wicket`.

**Negative**:
`poor shot`, `expensive over`, `expensive spell`, `very expensive spell`, `very expensive over`, `struggling for timing`, `momentum lost`, `pressure building`, `duck`, `golden duck`, `soft dismissal`, `failed to defend`, `too late`, `conceded record chase`, `left side in trouble`, `run out`, `sloppy`, `slowed`, `wasted`.

---

## 🧪 Smoke test

```bash
python -c "
import json, pandas as pd
from scoring import score_players, get_conman_of_match
data = json.load(open('data/matches.json'))['2026-04-25'][0]
df = pd.DataFrame(data['players'])
scored = score_players(df)
c = get_conman_of_match(scored)
print(f\"{data['title']} → {c['player']} ({c['team']}), score {c['conman_score']}\")
"
```

Expected output something like:
```
Delhi Capitals vs Punjab Kings → Axar Patel (DC), score ~85.0
```

---

## 📚 Roadmap

- [ ] Replace ESPN scrape with paid Cricbuzz/RapidAPI feed for reliable live data.
- [ ] Auto-pull commentary text per player and feed into the rules engine (currently summarised manually in `commentary_text`).
- [ ] Season-long cumulative Conman leaderboard.
- [ ] Compare Conman picks across matches with scatter plot.
- [ ] Season MVP / "Best Value Buy of the Tournament" view.

---

## ⚠️ Disclaimers

- Salary figures are based on the IPL 2026 official squad sheet you compiled in the knowledge base. Treat them as authoritative for the model, not for legal claims.
- "Conman" is a fun/editorial label — it's based on a value-vs-output gap, not on any allegation of wrongdoing.
- ESPN Cricinfo's terms restrict scraping. The bundled dataset is the recommended path for production use.
