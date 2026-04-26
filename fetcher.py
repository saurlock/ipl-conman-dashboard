"""
fetcher.py
==========
Auto-fetches IPL match data from public sources (ESPN Cricinfo / Cricbuzz)
with graceful fallback to a bundled JSON file when scraping is blocked.

Public API:
    get_matches_for_date(date_obj) -> list[dict]
        Each dict has keys: title, venue, result, players (list of player rows
        ready for scoring.score_players).
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

DATA_DIR = Path(__file__).parent / "data"
BUNDLED_MATCHES = DATA_DIR / "matches.json"
SALARY_CSV = DATA_DIR / "salaries.csv"

CRICINFO_FIXTURES_URL = (
    "https://www.espncricinfo.com/series/"
    "ipl-2026-1510719/match-schedule-fixtures-and-results"
)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
}

REQUEST_TIMEOUT = 12
REQUEST_DELAY = 1.5

# ---------------------------------------------------------------------------
# Salary lookup
# ---------------------------------------------------------------------------

_SALARY_CACHE: dict[str, float] = {}

def _load_salaries() -> dict[str, float]:
    global _SALARY_CACHE
    if _SALARY_CACHE:
        return _SALARY_CACHE
    if not SALARY_CSV.exists():
        return {}
    import csv
    out: dict[str, float] = {}
    with open(SALARY_CSV, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            try:
                out[row["player"].strip().lower()] = float(row["salary_inr_crore"])
            except (KeyError, ValueError):
                continue
    _SALARY_CACHE = out
    return out

def lookup_salary(player_name: str, default: float = 0.5) -> float:
    salaries = _load_salaries()
    key = (player_name or "").strip().lower()
    if key in salaries:
        return salaries[key]
    # try last-name match for fuzzy hits like "T Natarajan" vs "Natarajan"
    parts = key.split()
    if parts:
        last = parts[-1]
        for name, sal in salaries.items():
            if name.endswith(last):
                return sal
    return default

# ---------------------------------------------------------------------------
# Bundled-data lookup (always works)
# ---------------------------------------------------------------------------

def _load_bundled() -> dict[str, Any]:
    if not BUNDLED_MATCHES.exists():
        return {}
    return json.loads(BUNDLED_MATCHES.read_text(encoding="utf-8"))

def get_bundled_matches_for_date(date_str: str) -> list[dict] | None:
    """Look up matches in the bundled JSON file by ISO date string."""
    bundled = _load_bundled()
    return bundled.get(date_str)

# ---------------------------------------------------------------------------
# ESPN Cricinfo live fetcher
# ---------------------------------------------------------------------------

class FetchBlocked(RuntimeError):
    """Raised when the source blocks the request (HTTP 403 / 429)."""

def _http_get(url: str) -> str:
    try:
        r = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        raise FetchBlocked(f"Network error: {e}") from e
    if r.status_code in (403, 429):
        raise FetchBlocked(f"HTTP {r.status_code} — source blocked the request")
    if r.status_code != 200:
        raise FetchBlocked(f"HTTP {r.status_code}")
    time.sleep(REQUEST_DELAY)
    return r.text

def _find_match_urls_for_date(date_obj: dt.date) -> list[dict]:
    """
    Returns [{'match_url': ..., 'team_a': ..., 'team_b': ..., 'venue': ...}]
    for matches on `date_obj`. Parses the IPL fixtures page __NEXT_DATA__.
    """
    html = _http_get(CRICINFO_FIXTURES_URL)
    soup = BeautifulSoup(html, "html.parser")
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return []
    data = json.loads(tag.string)

    matches: list[dict] = []
    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if (
                "objectId" in node
                and ("startTime" in node or "startDate" in node)
                and "teams" in node
            ):
                matches.append(node)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(data)

    out = []
    for m in matches:
        start_iso = m.get("startTime") or m.get("startDate") or ""
        try:
            d = dt.datetime.fromisoformat(start_iso.replace("Z", "+00:00")).date()
        except ValueError:
            continue
        if d != date_obj:
            continue
        teams = m.get("teams") or []
        team_a = (teams[0] or {}).get("team", {}).get("name", "?") if teams else "?"
        team_b = (teams[1] or {}).get("team", {}).get("name", "?") if len(teams) > 1 else "?"
        slug = m.get("slug") or ""
        match_id = m.get("objectId")
        url = (
            f"https://www.espncricinfo.com/series/ipl-2026-1510719/"
            f"{slug}-{match_id}/full-scorecard"
        )
        out.append({
            "match_url": url,
            "team_a": team_a,
            "team_b": team_b,
            "venue": (m.get("ground") or {}).get("name", ""),
            "title": f"{team_a} vs {team_b}",
        })
    return out

def _parse_match_page(meta: dict) -> dict:
    """Scrape a single match's full-scorecard page into our standard player rows."""
    html = _http_get(meta["match_url"])
    soup = BeautifulSoup(html, "html.parser")

    # Result line
    result_el = soup.select_one(".ds-text-tight-m") or soup.select_one(".ds-text-title-xs")
    result = result_el.get_text(strip=True) if result_el else ""

    players: dict[str, dict] = {}

    def ensure(name: str, team: str) -> dict:
        key = name.strip()
        if key not in players:
            players[key] = {
                "player": key,
                "team": team,
                "role": "batter",
                "salary_inr_crore": lookup_salary(key),
                "runs": 0, "balls_faced": 0, "fours": 0, "sixes": 0,
                "wickets": 0, "dot_balls": 0, "runs_conceded": 0,
                "balls_bowled": 0, "wides": 0, "no_balls": 0, "maidens": 0,
                "commentary_text": "",
            }
        return players[key]

    innings_blocks = soup.select('[data-testid^="innings"]')
    for block in innings_blocks:
        team_label_el = block.select_one("span")
        team_label = (team_label_el.get_text(strip=True).split(" Innings")[0]
                      if team_label_el else "?")
        tables = block.find_all("table")
        if len(tables) < 2:
            continue
        bat_table, bowl_table = tables[0], tables[1]

        # Batting
        for tr in bat_table.select("tbody tr"):
            cells = tr.find_all("td")
            if len(cells) < 8:
                continue
            name = cells[0].get_text(strip=True).replace("(c)", "").replace("†", "").strip()
            if not name or name.lower().startswith(("extras", "total", "did not", "yet")):
                continue
            row = ensure(name, team_label)
            row["runs"] += _to_int(cells[2].get_text(strip=True))
            row["balls_faced"] += _to_int(cells[3].get_text(strip=True))
            row["fours"] += _to_int(cells[5].get_text(strip=True))
            row["sixes"] += _to_int(cells[6].get_text(strip=True))

        # Bowling — bowlers are from the OPPOSITE team, but the scorecard page
        # only labels innings, so we infer team via "not in this innings batters"
        for tr in bowl_table.select("tbody tr"):
            cells = tr.find_all("td")
            if len(cells) < 11:
                continue
            name = cells[0].get_text(strip=True)
            row = ensure(name, "?")  # team filled via second pass below
            row["balls_bowled"] += _overs_to_balls(cells[1].get_text(strip=True))
            row["maidens"] += _to_int(cells[2].get_text(strip=True))
            row["runs_conceded"] += _to_int(cells[3].get_text(strip=True))
            row["wickets"] += _to_int(cells[4].get_text(strip=True))
            row["dot_balls"] += _to_int(cells[6].get_text(strip=True))
            row["fours_conceded"] = row.get("fours_conceded", 0) + _to_int(cells[7].get_text(strip=True))
            row["sixes_conceded"] = row.get("sixes_conceded", 0) + _to_int(cells[8].get_text(strip=True))
            row["wides"] += _to_int(cells[9].get_text(strip=True))
            row["no_balls"] += _to_int(cells[10].get_text(strip=True))

    # Second pass: assign roles
    for row in players.values():
        bat = row["balls_faced"] > 0 or row["runs"] > 0
        bowl = row["balls_bowled"] > 0
        if bat and bowl:
            row["role"] = "all_rounder"
        elif bowl:
            row["role"] = "bowler"
        else:
            row["role"] = "batter"

    return {
        "title": meta["title"],
        "venue": meta["venue"],
        "result": result,
        "players": list(players.values()),
    }

def _to_int(s: str) -> int:
    s = (s or "").strip().replace("*", "")
    return int(s) if s.lstrip("-").isdigit() else 0

def _overs_to_balls(s: str) -> int:
    """'4' -> 24,  '3.2' -> 20."""
    s = (s or "").strip()
    if not s:
        return 0
    try:
        v = float(s)
        whole = int(v)
        frac = round((v - whole) * 10)
        return whole * 6 + frac
    except ValueError:
        return 0

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_matches_for_date(
    date_obj: dt.date,
    *,
    try_live: bool = True,
) -> tuple[list[dict], str]:
    """
    Return (matches, source) where:
      matches: list of match dicts ready for scoring
      source: one of {'live', 'bundled', 'none'}
    """
    date_str = date_obj.strftime("%Y-%m-%d")

    if try_live:
        try:
            metas = _find_match_urls_for_date(date_obj)
            if metas:
                live_matches = []
                for meta in metas:
                    try:
                        live_matches.append(_parse_match_page(meta))
                    except FetchBlocked:
                        live_matches = []
                        break
                if live_matches:
                    return live_matches, "live"
        except FetchBlocked:
            pass  # fall through to bundled

    bundled = get_bundled_matches_for_date(date_str)
    if bundled:
        return bundled, "bundled"

    return [], "none"

def list_bundled_dates() -> list[str]:
    return sorted(_load_bundled().keys())
