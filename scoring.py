"""
scoring.py
==========
Core scoring engine for the IPL Conman Dashboard.

Implements the formula defined in the knowledge base:
  Conman Score = 0.45 * salary_norm
               + 0.30 * underperformance_norm
               + 0.25 * negative_impact_norm
  (all normalised to the match cohort, scaled to 100)
"""

from __future__ import annotations
import pandas as pd

# ---------------------------------------------------------------------------
# Commentary phrase rules
# ---------------------------------------------------------------------------

POSITIVE_PHRASES: dict[str, float] = {
    "turning point": 3.0,
    "massive wicket": 3.0,
    "huge over": 2.5,
    "excellent spell": 2.5,
    "breaks the partnership": 2.0,
    "timely boundary": 1.5,
    "swings the game": 3.0,
    "clutch": 2.0,
    "rescued the chase": 3.0,
    "match-winning": 3.0,
    "fighting knock": 1.5,
    "fast start": 1.0,
    "record chase": 2.0,
    "century": 2.0,
    "fifty": 1.0,
    "useful spell": 1.0,
    "useful finish": 1.0,
    "explosive start": 2.0,
    "picked wickets": 1.5,
    "big wicket": 2.0,
}

NEGATIVE_PHRASES: dict[str, float] = {
    "poor shot": -2.5,
    "expensive over": -2.5,
    "expensive spell": -2.5,
    "very expensive spell": -3.0,
    "very expensive over": -3.0,
    "struggling for timing": -1.5,
    "momentum lost": -2.0,
    "pressure building": -1.5,
    "duck": -2.5,
    "golden duck": -3.0,
    "soft dismissal": -3.0,
    "failed to defend": -2.5,
    "too late": -1.0,
    "conceded record chase": -3.0,
    "left side in trouble": -2.5,
    "run out": -2.5,
    "sloppy": -1.5,
    "slowed": -1.0,
    "wasted": -1.5,
}

ROLE_BASELINES: dict[str, float] = {
    "batter": 26.0,
    "wk": 30.0,
    "bowler": 28.0,
    "all_rounder": 36.0,
}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def commentary_score(text: str) -> float:
    """Score a commentary blob by adding/subtracting per matched phrase."""
    text = (text or "").lower()
    score = 0.0
    for phrase, val in POSITIVE_PHRASES.items():
        if phrase in text:
            score += val
    for phrase, val in NEGATIVE_PHRASES.items():
        if phrase in text:
            score += val
    return score

def strike_rate(runs: int, balls: int) -> float:
    if balls <= 0:
        return 0.0
    return round((runs / balls) * 100, 2)

def economy(runs_conceded: int, balls_bowled: int) -> float:
    if balls_bowled <= 0:
        return 0.0
    return round(runs_conceded / (balls_bowled / 6), 2)

def normalize_series(s: pd.Series) -> pd.Series:
    if len(s) == 0:
        return s
    if s.max() == s.min():
        return pd.Series([0.5] * len(s), index=s.index)
    return (s - s.min()) / (s.max() - s.min())

# ---------------------------------------------------------------------------
# Production scores
# ---------------------------------------------------------------------------

def batter_production_score(row: pd.Series, team_sr: float) -> float:
    runs = row["runs"]
    balls = row["balls_faced"]
    fours = row["fours"]
    sixes = row["sixes"]
    sr = strike_rate(runs, balls)

    sr_bonus = max(0.0, sr - team_sr)
    duck_penalty = 1 if runs == 0 and balls > 0 else 0
    boundary_balls = fours + sixes
    dot_balls_faced = max(0, balls - boundary_balls)

    score = (
        0.8 * runs
        + 0.15 * sr_bonus
        + 1.5 * fours
        + 2.5 * sixes
        - 0.25 * dot_balls_faced
        - 8 * duck_penalty
    )
    return round(score, 2)

def bowler_production_score(row: pd.Series) -> float:
    score = (
        20 * row["wickets"]
        + 1.2 * row["dot_balls"]
        - 0.8 * row["runs_conceded"]
        - 6 * row["no_balls"]
        - 3 * row["wides"]
        + 8 * row["maidens"]
    )
    return round(score, 2)

# ---------------------------------------------------------------------------
# Match-value scoring
# ---------------------------------------------------------------------------

def expected_match_value(row: pd.Series, max_salary: float) -> float:
    salary_norm = row["salary_inr_crore"] / max_salary if max_salary > 0 else 0
    base = ROLE_BASELINES.get(row["role"], 24.0)
    return round(base * salary_norm, 2)

def actual_match_value(row: pd.Series, team_sr: float) -> float:
    bat_val = 0.0
    bowl_val = 0.0
    if row["role"] in ("batter", "wk", "all_rounder"):
        bat_val = batter_production_score(row, team_sr)
    if row["role"] in ("bowler", "all_rounder"):
        bowl_val = bowler_production_score(row)
    raw = bat_val + bowl_val
    impact = row.get("commentary_impact", 0.0)
    return round((0.65 * raw) + (0.35 * impact), 2)

# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

REQUIRED_COLS = [
    "player", "team", "role", "salary_inr_crore",
    "runs", "balls_faced", "fours", "sixes",
    "wickets", "dot_balls", "runs_conceded", "balls_bowled",
    "wides", "no_balls", "maidens", "commentary_text",
]

def _ensure_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for col in REQUIRED_COLS:
        if col not in df.columns:
            if col in ("player", "team", "role", "commentary_text"):
                df[col] = ""
            else:
                df[col] = 0
    # numeric coercion
    num_cols = [c for c in REQUIRED_COLS
                if c not in ("player", "team", "role", "commentary_text")]
    for c in num_cols:
        df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)
    return df

def score_players(df: pd.DataFrame) -> pd.DataFrame:
    """Take a per-player match dataframe and return scored, conman-ranked frame."""
    df = _ensure_columns(df)
    if df.empty:
        return df

    max_salary = max(df["salary_inr_crore"].max(), 0.01)

    # team strike rate map
    team_sr_map = {}
    for team, team_df in df.groupby("team"):
        team_runs = team_df["runs"].sum()
        team_balls = max(team_df["balls_faced"].sum(), 1)
        team_sr_map[team] = strike_rate(team_runs, team_balls)

    df["commentary_impact"] = df["commentary_text"].apply(commentary_score)
    df["team_sr"] = df["team"].map(team_sr_map)
    df["strike_rate"] = df.apply(
        lambda r: strike_rate(r["runs"], r["balls_faced"]), axis=1
    )
    df["economy"] = df.apply(
        lambda r: economy(r["runs_conceded"], r["balls_bowled"]), axis=1
    )
    df["actual_match_value"] = df.apply(
        lambda r: actual_match_value(r, r["team_sr"]), axis=1
    )
    df["expected_match_value"] = df.apply(
        lambda r: expected_match_value(r, max_salary), axis=1
    )
    df["value_over_salary"] = (
        df["actual_match_value"] - df["expected_match_value"]
    )

    df["salary_norm"] = df["salary_inr_crore"] / max_salary
    df["underperformance"] = (
        df["expected_match_value"] - df["actual_match_value"]
    ).clip(lower=0)
    df["negative_commentary"] = (-df["commentary_impact"]).clip(lower=0)

    underperf_norm = normalize_series(df["underperformance"])
    neg_impact_norm = normalize_series(df["negative_commentary"])

    df["conman_score"] = (
        100 * (
            0.45 * df["salary_norm"]
            + 0.30 * underperf_norm
            + 0.25 * neg_impact_norm
        )
    ).round(1)

    return df.sort_values("conman_score", ascending=False).reset_index(drop=True)

def get_conman_of_match(scored_df: pd.DataFrame) -> dict:
    if scored_df.empty:
        return {"player": None, "reason": "No players found."}

    worst = scored_df.iloc[0]

    if worst["salary_norm"] >= 0.75:
        salary_label = "premium salary"
    elif worst["salary_norm"] >= 0.45:
        salary_label = "high salary"
    else:
        salary_label = "meaningful salary"

    if worst["value_over_salary"] < -15:
        perf_label = "massively underperformed"
    elif worst["value_over_salary"] < -5:
        perf_label = "underperformed"
    else:
        perf_label = "failed to create enough value"

    if worst["commentary_impact"] <= -2:
        impact_label = "and had strongly negative match impact"
    elif worst["commentary_impact"] < 0:
        impact_label = "and had slightly negative match impact"
    else:
        impact_label = "with limited positive impact"

    reason = (
        f"{worst['player']} is the Conman of the Match because he carried "
        f"{salary_label}, {perf_label} for his role, {impact_label}. "
        f"Salary ₹{worst['salary_inr_crore']:.2f} Cr, "
        f"actual value {worst['actual_match_value']:.1f}, "
        f"expected value {worst['expected_match_value']:.1f}, "
        f"conman score {worst['conman_score']:.1f}."
    )
    return {
        "player": worst["player"],
        "team": worst["team"],
        "role": worst["role"],
        "salary_inr_crore": float(worst["salary_inr_crore"]),
        "conman_score": float(worst["conman_score"]),
        "actual_match_value": float(worst["actual_match_value"]),
        "expected_match_value": float(worst["expected_match_value"]),
        "value_over_salary": float(worst["value_over_salary"]),
        "commentary_impact": float(worst["commentary_impact"]),
        "reason": reason,
    }
