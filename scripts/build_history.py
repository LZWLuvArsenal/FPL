"""Builds the all-time head-to-head archive in data/history/ (see src/h2h_history.py for the format):

- team_results.csv from football-data.co.uk's per-season Premier League CSVs (1993/94 onwards).
- player_matches.csv.gz from the vaastav/Fantasy-Premier-League GitHub archive (2016/17 onwards).

Only completed seasons are archived; the page reads the current one live from the FPL API. Run from
the daily snapshot workflow: it exits early unless a newly completed season is missing, so in practice
it only downloads anything once a year, after the summer reset. Pass --force to rebuild regardless.
"""
from __future__ import annotations

import csv
import io
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.h2h_history import (  # noqa: E402
    HISTORY_DIR,
    PLAYER_MATCHES_PATH,
    TEAM_RESULTS_PATH,
    load_player_matches,
    load_team_results,
    team_key,
)
from src.utils import season_name  # noqa: E402

FOOTBALL_DATA_URL = "https://www.football-data.co.uk/mmz4281/{code}/E0.csv"
VAASTAV_URL = "https://raw.githubusercontent.com/vaastav/Fantasy-Premier-League/master/data"
FIRST_RESULTS_SEASON = 1993
FIRST_PLAYER_SEASON = 2016

session = requests.Session()
session.headers.update({"User-Agent": "fpl-dashboard/1.0"})


def fetch(url: str) -> bytes:
    resp = session.get(url, timeout=60)
    resp.raise_for_status()
    return resp.content


def label(year: int) -> str:
    return f"{year}-{(year + 1) % 100:02d}"


def last_completed_season_year() -> int:
    """Start year of the most recent finished season, e.g. 2025 during 2026-27."""
    try:
        resp = session.get("https://fantasy.premierleague.com/api/bootstrap-static/", timeout=30)
        resp.raise_for_status()
        return int(season_name(resp.json())[:4]) - 1
    except (requests.RequestException, ValueError, KeyError, IndexError):
        today = date.today()
        return (today.year if today.month >= 8 else today.year - 1) - 1


def _parse_date(s: str) -> str:
    for fmt in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"Unrecognised date {s!r}")


def build_team_results(last_year: int) -> pd.DataFrame:
    frames = []
    for year in range(FIRST_RESULTS_SEASON, last_year + 1):
        code = f"{year % 100:02d}{(year + 1) % 100:02d}"
        # csv rather than pd.read_csv: some seasons have ragged rows (betting columns added mid-file),
        # and only the first few columns matter here.
        text = fetch(FOOTBALL_DATA_URL.format(code=code)).decode("utf-8-sig", errors="replace")
        reader = csv.reader(io.StringIO(text))
        header = [c.strip().lstrip("﻿") for c in next(reader)]
        idx = {c: header.index(c) for c in ("Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG")}
        raw = pd.DataFrame(
            [{c: row[i].strip() for c, i in idx.items()} for row in reader if len(row) > max(idx.values())]
        )
        # Older files are padded with blank rows.
        raw = raw[(raw["HomeTeam"] != "") & (raw["FTHG"] != "")]
        df = pd.DataFrame(
            {
                "season": label(year),
                "date": raw["Date"].map(_parse_date),
                "home": raw["HomeTeam"].str.strip(),
                "away": raw["AwayTeam"].str.strip(),
                "home_goals": raw["FTHG"].astype(int),
                "away_goals": raw["FTAG"].astype(int),
            }
        )
        df["home_key"] = df["home"].map(team_key)
        df["away_key"] = df["away"].map(team_key)
        print(f"  results {label(year)}: {len(df)} matches")
        frames.append(df)
    cols = ["season", "date", "home", "away", "home_key", "away_key", "home_goals", "away_goals"]
    return pd.concat(frames, ignore_index=True)[cols].sort_values(["date", "home"]).reset_index(drop=True)


def _season_team_names(season: str, master: pd.DataFrame) -> dict[int, str]:
    try:
        teams = pd.read_csv(io.BytesIO(fetch(f"{VAASTAV_URL}/{season}/teams.csv")), encoding="latin-1")
        return dict(zip(teams["id"], teams["name"]))
    except requests.HTTPError:
        sub = master[master["season"] == season]
        return dict(zip(sub["team"], sub["team_name"]))


def build_player_matches(last_year: int) -> pd.DataFrame:
    master = pd.read_csv(io.BytesIO(fetch(f"{VAASTAV_URL}/master_team_list.csv")), encoding="latin-1")
    frames = []
    for year in range(FIRST_PLAYER_SEASON, last_year + 1):
        season = label(year)
        players = pd.read_csv(
            io.BytesIO(fetch(f"{VAASTAV_URL}/{season}/players_raw.csv")), usecols=["id", "code"], encoding="latin-1"
        )
        team_names = _season_team_names(season, master)
        gws = pd.read_csv(io.BytesIO(fetch(f"{VAASTAV_URL}/{season}/gws/merged_gw.csv")), encoding="latin-1")
        gws = gws[gws["minutes"] > 0].drop_duplicates(subset=["element", "fixture"])
        df = pd.DataFrame(
            {
                "season": season,
                "date": gws["kickoff_time"].astype(str).str[:10],
                "code": gws["element"].map(dict(zip(players["id"], players["code"]))),
                "opp_key": gws["opponent_team"].map(team_names).map(team_key, na_action="ignore"),
                "was_home": gws["was_home"].astype(str).str.lower().eq("true").astype(int),
                "minutes": gws["minutes"].astype(int),
                "goals": gws["goals_scored"].astype(int),
                "assists": gws["assists"].astype(int),
                "xg": pd.to_numeric(gws["expected_goals"], errors="coerce") if "expected_goals" in gws else None,
                "xa": pd.to_numeric(gws["expected_assists"], errors="coerce") if "expected_assists" in gws else None,
            }
        )
        missing = df["code"].isna().sum() + df["opp_key"].isna().sum()
        if missing:
            print(f"  warning: {missing} unmapped player/opponent ids in {season}, dropped")
        df = df.dropna(subset=["code", "opp_key"])
        df["code"] = df["code"].astype(int)
        print(f"  players {season}: {len(df)} appearances")
        frames.append(df)
    return pd.concat(frames, ignore_index=True).sort_values(["code", "date"]).reset_index(drop=True)


def main() -> None:
    force = "--force" in sys.argv
    last_year = last_completed_season_year()
    target = label(last_year)
    have_results = load_team_results()["season"].max() if TEAM_RESULTS_PATH.exists() else None
    have_players = load_player_matches()["season"].max() if PLAYER_MATCHES_PATH.exists() else None
    if not force and have_results == target and have_players == target:
        print(f"History archive already covers up to {target}; nothing to do.")
        return

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Building head-to-head history up to {target}...")
    results = build_team_results(last_year)
    results.to_csv(TEAM_RESULTS_PATH, index=False)
    print(f"Saved {len(results)} results to {TEAM_RESULTS_PATH}")
    players = build_player_matches(last_year)
    players.to_csv(PLAYER_MATCHES_PATH, index=False, float_format="%.2f", compression={"method": "gzip", "mtime": 0})
    print(f"Saved {len(players)} appearances to {PLAYER_MATCHES_PATH}")


if __name__ == "__main__":
    main()
