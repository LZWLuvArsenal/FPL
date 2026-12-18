"""All-time Premier League head-to-head history, read from files archived in data/history/ by
scripts/build_history.py — so the Head-to-Head page doesn't depend on any third-party site being up.

- team_results.csv: every PL result since 1993/94, from football-data.co.uk.
- player_matches.csv.gz: every PL appearance since 2016/17, from the vaastav/Fantasy-Premier-League
  archive of FPL's own gameweek data. Players are keyed by FPL's `code`, which (unlike `id`) stays the
  same from season to season, so no name matching is involved.

Both files only hold *completed* seasons; the page adds the current season live from the FPL API.
Clubs are matched by `team_key`, a canonical name, because each source spells clubs differently and
FPL itself renames them between seasons (e.g. "Ipswich" one year, "Ipswich Town" the next).

No Streamlit import here, so the build script can run in the bare GitHub Actions environment.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

HISTORY_DIR = Path(__file__).resolve().parent.parent / "data" / "history"
TEAM_RESULTS_PATH = HISTORY_DIR / "team_results.csv"
PLAYER_MATCHES_PATH = HISTORY_DIR / "player_matches.csv.gz"

# Spellings that suffix-stripping alone can't reconcile. Keys are lowercased source names.
_ALIASES = {
    "man united": "man utd",
    "manchester united": "man utd",
    "manchester city": "man city",
    "tottenham": "spurs",
    "tottenham hotspur": "spurs",
    "sheffield united": "sheffield utd",
    "sheffield wednesday": "sheffield weds",
    "nottingham forest": "nott'm forest",
    "wolverhampton wanderers": "wolves",
    "wolverhampton": "wolves",
    "west bromwich albion": "west brom",
    "brighton & hove albion": "brighton",
    "brighton and hove albion": "brighton",
    "afc bournemouth": "bournemouth",
    "queens park rangers": "qpr",
}
_SUFFIXES = (" city", " town", " united", " county", " athletic", " rovers", " wanderers", " fc")


def team_key(name: str) -> str:
    """Canonical club key: 'Ipswich Town', 'Ipswich' -> 'ipswich'; 'Man United', 'Man Utd' -> 'man utd'."""
    n = " ".join(str(name).lower().replace("’", "'").split())
    if n in _ALIASES:
        return _ALIASES[n]
    for suffix in _SUFFIXES:
        if n.endswith(suffix):
            stem = n[: -len(suffix)]
            # "Man City" / "Sheffield United" style names need the suffix to stay distinct.
            if stem and stem not in ("man", "sheffield"):
                return stem
    return n


def format_season(season: str) -> str:
    """'2016-17' -> '2016/17'."""
    return season.replace("-", "/")


def load_team_results() -> pd.DataFrame:
    """Columns: season, date, home, away, home_key, away_key, home_goals, away_goals."""
    if not TEAM_RESULTS_PATH.exists():
        return pd.DataFrame(columns=["season", "date", "home", "away", "home_key", "away_key", "home_goals", "away_goals"])
    return pd.read_csv(TEAM_RESULTS_PATH, dtype={"season": str, "date": str})


def load_player_matches() -> pd.DataFrame:
    """Columns: season, date, code, opp_key, was_home, minutes, goals, assists, xg, xa (xg/xa blank
    before 2022/23, when FPL started publishing them)."""
    if not PLAYER_MATCHES_PATH.exists():
        return pd.DataFrame(
            columns=["season", "date", "code", "opp_key", "was_home", "minutes", "goals", "assists", "xg", "xa"]
        )
    return pd.read_csv(PLAYER_MATCHES_PATH, dtype={"season": str, "date": str})


def current_season_team_results(fixtures: list[dict], teams: list[dict], season: str) -> pd.DataFrame:
    """This season's finished FPL fixtures, in the same shape as load_team_results()."""
    names = {t["id"]: t["name"] for t in teams}
    rows = [
        {
            "season": season,
            "date": (f.get("kickoff_time") or "")[:10],
            "home": names[f["team_h"]],
            "away": names[f["team_a"]],
            "home_key": team_key(names[f["team_h"]]),
            "away_key": team_key(names[f["team_a"]]),
            "home_goals": int(f["team_h_score"]),
            "away_goals": int(f["team_a_score"]),
        }
        for f in fixtures
        if f.get("finished") and f.get("team_h_score") is not None and f.get("team_a_score") is not None
    ]
    return pd.DataFrame(rows, columns=load_team_results().columns)


def team_h2h(results: pd.DataFrame, key_a: str, key_b: str) -> pd.DataFrame:
    """Every meeting between two clubs, oldest first."""
    mask = ((results["home_key"] == key_a) & (results["away_key"] == key_b)) | (
        (results["home_key"] == key_b) & (results["away_key"] == key_a)
    )
    return results[mask].sort_values("date").reset_index(drop=True)
