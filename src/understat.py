"""Unofficial client for understat.com — used for the Team Stats page's advanced team metrics
(PPDA, deep completions, xPTS), which the official FPL API does not expose. Understat is not affiliated with the Premier League or FPL; this hits the same internal
AJAX endpoints their own site's JS uses, so it can break if they change their backend.
"""
from __future__ import annotations

import re
from datetime import date

import requests
import streamlit as st

BASE_URL = "https://understat.com"

_session = requests.Session()
_session.headers.update(
    {
        "User-Agent": "Mozilla/5.0 (fpl-dashboard; personal research use)",
        "X-Requested-With": "XMLHttpRequest",
    }
)

# Understat spells a handful of clubs differently to the FPL API's short/colloquial names.
TEAM_NAME_ALIASES = {
    "man utd": "Manchester United",
    "man city": "Manchester City",
    "spurs": "Tottenham",
    "wolves": "Wolverhampton Wanderers",
    "nott'm forest": "Nottingham Forest",
    "west brom": "West Bromwich Albion",
    "sheffield utd": "Sheffield United",
    "newcastle": "Newcastle United",
}


class UnderstatUnavailable(requests.RequestException):
    """Understat answered, but not with data — e.g. its "We will come back soon" maintenance page,
    which it serves with HTTP 200 on every URL."""


def _json(resp: requests.Response):
    resp.raise_for_status()
    try:
        return resp.json()
    except ValueError:
        raise UnderstatUnavailable(
            "understat.com returned a web page instead of data — the site is probably down for maintenance."
        ) from None


def understat_team_name(fpl_name: str) -> str:
    return TEAM_NAME_ALIASES.get(fpl_name.strip().lower(), fpl_name)


def format_season(season: str) -> str:
    return f"{season}/{str(int(season) + 1)[-2:]}"


@st.cache_data(ttl=3600)
def current_season(league: str = "EPL") -> str:
    """The season Understat's own league page defaults to — safer than computing one from
    today's date, since that can disagree with Understat by a season around the July/August
    turnover (pre-season vs. the previous season not yet archived)."""
    resp = _session.get(f"{BASE_URL}/league/{league}", timeout=15)
    resp.raise_for_status()
    match = re.search(r'value="(\d{4})"\s+selected', resp.text)
    if match:
        return match.group(1)
    return str(date.today().year if date.today().month >= 7 else date.today().year - 1)


@st.cache_data(ttl=3600)
def get_league_team_data(season: str, league: str = "EPL") -> dict:
    """Per-team, match-by-match season data: xG, xGA, PPDA, deep completions, xPTS, etc."""
    resp = _session.get(f"{BASE_URL}/getLeagueData/{league}/{season}", timeout=15)
    return _json(resp)["teams"]


def aggregate_team_season(history: list[dict]) -> dict:
    ppda_att = sum(h["ppda"]["att"] for h in history)
    ppda_def = sum(h["ppda"]["def"] for h in history)
    oppda_att = sum(h["ppda_allowed"]["att"] for h in history)
    oppda_def = sum(h["ppda_allowed"]["def"] for h in history)
    return {
        "matches": len(history),
        "xg": sum(h["xG"] for h in history),
        "xga": sum(h["xGA"] for h in history),
        "npxg": sum(h["npxG"] for h in history),
        "npxga": sum(h["npxGA"] for h in history),
        "deep": sum(h["deep"] for h in history),
        "deep_allowed": sum(h["deep_allowed"] for h in history),
        "ppda": ppda_att / ppda_def if ppda_def else None,
        "ppda_allowed": oppda_att / oppda_def if oppda_def else None,
        "xpts": sum(h["xpts"] for h in history),
    }
