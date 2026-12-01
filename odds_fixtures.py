"""
Fixtures and final scores from The Odds API, for tracked LEAGUE competitions
the RapidAPI football feed does not carry (1 Dec 2026).

Why this exists. Since the provider change of 30 Nov 2026 (see feed_status.py),
`football-get-matches-by-date` returns a fixed ~50-match subset of each date,
the same subset on every call. Every league-scoped endpoint answers empty:
`football-get-all-matches-by-league` (0 matches for any id, old or new),
`football-get-league-detail`, `football-get-list-all-team`. And
`football-get-matches-by-date-and-league` ignores the league and returns the
same capped date list. So the feed has no per-league route.

Measured 1 Dec 2026 against ESPN's per-league schedules for 24-30 Nov: every
Premier League, Bundesliga, LaLiga, Serie A, Ligue 1, Champions League, Europa
League and Conference League match was in the feed (102 of 102). The Belgian
Pro League was 0 of 9. No Belgian league match appears in ANY bucket from 12 Nov
to 11 Dec, so Jupiler has no feed fixtures to find an id for.

The Odds API is the per-league source the bot already pays for:
  * fixtures: /v4/sports/{key}/events. It is NOT billed (x-requests-used 0,
    checked 1 Dec 2026), at one call per listed competition per picks run.
  * scores: /v4/sports/{key}/scores?daysFrom=3 costs 2 credits a call. It is
    called only for a pending row in one of these competitions that the feed
    does not have, at least SCORES_AFTER_KICKOFF_MIN after kickoff and at most
    3 days after. One response per sport key is cached for SCORES_TTL.

LEAGUES ONLY. A league match has no extra time, so the Odds API's final score is
the 90-minute score every market settles on. Its scores carry no ET/penalty
flag and no aggregate, so a cup or a UEFA knockout must NEVER be added here.

A fixture from here has no feed match id and no team ids. Form and H2H are
therefore empty for it, and the Opus stat averages are UNAVAILABLE. Each one
is logged at WARNING by its consumer.
"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from datetime import date, datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

ODDS_API_HOST = "https://api.the-odds-api.com/v4"

# Competition -> Odds API sport key. LEAGUE competitions only (see above). The
# keys mirror main.ODDS_API_SPORT_KEYS; tests pin that they agree.
FALLBACK_SPORT_KEYS: dict[str, str] = {
    "Jupiler Pro League": "soccer_belgium_first_div",
    "Premier League": "soccer_epl",
    "Bundesliga": "soccer_germany_bundesliga",
    "La Liga": "soccer_spain_la_liga",
    "Serie A": "soccer_italy_serie_a",
    "Ligue 1": "soccer_france_ligue_one",
}
FALLBACK_COMPETITIONS = frozenset(FALLBACK_SPORT_KEYS)

SOURCE = "odds-api"

# A league match ends ~110 min after kickoff. The /scores call is billed, so it
# is not made before a result can exist.
SCORES_AFTER_KICKOFF_MIN = 115
SCORES_DAYS_FROM = 3                      # the API's maximum lookback
SCORES_TTL = timedelta(minutes=25)        # one call serves a settlement poll pair

_scores_cache: dict[str, tuple[datetime, list[dict]]] = {}


def _iso_z(dt: datetime) -> str:
    """The feed's kickoff format ('2026-12-11T19:45:00.000Z'), so both sources read alike."""
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _get(path: str, params: dict, *, job: str) -> list[dict] | None:
    """One Odds API GET. On failure: logged by status/type only (the URL carries the key)."""
    from usage_tracker import note_odds_api_failure

    api_key = os.environ.get("ODDS_API_KEY")
    if not api_key:
        return None
    try:
        resp = requests.get(f"{ODDS_API_HOST}{path}", params={"apiKey": api_key, **params},
                            timeout=15)
    except Exception as exc:
        # Never str(exc): a requests error message embeds the URL, key included.
        note_odds_api_failure(job, exc=exc)
        return None
    if not resp.ok:
        note_odds_api_failure(job, resp=resp)
        return None
    try:
        data = resp.json()
    except ValueError as exc:
        note_odds_api_failure(job, exc=exc)
        return None
    return data if isinstance(data, list) else None


# ── Fixtures ─────────────────────────────────────────────────────────────────

def fixtures_from_events(events: list[dict], after: datetime, until: datetime) -> list[dict]:
    """
    Odds API events -> fixture summaries in main.build_fixture_summary's shape,
    for kickoffs in (after, until]. Pure. A summary from here has no match id or
    team ids, and carries `fixture_source` so it can be told apart in the logs
    (the prompt payloads strip it).
    """
    out = []
    for ev in events or []:
        ko = _parse(ev.get("commence_time"))
        home, away = ev.get("home_team"), ev.get("away_team")
        if ko is None or not home or not away or not (after < ko <= until):
            continue
        out.append({
            "match_id": None,
            "home": home,
            "away": away,
            "kickoff_utc": _iso_z(ko),
            "home_id": None,
            "away_id": None,
            "fixture_source": SOURCE,
        })
    return sorted(out, key=lambda f: f["kickoff_utc"])


def upcoming_fixtures(competition: str, after: datetime, until: datetime) -> list[dict]:
    """This competition's fixtures in (after, until] from the free /events list."""
    key = FALLBACK_SPORT_KEYS.get(competition)
    if not key:
        return []
    events = _get(f"/sports/{key}/events", {}, job="football-picks fixtures")
    return fixtures_from_events(events or [], after, until)


# ── Scores (settlement) ──────────────────────────────────────────────────────

def scores_due(kickoff_utc: str | None, pick_date: date, now: datetime | None = None) -> bool:
    """
    True when a billed /scores call can find this row's result: at least
    SCORES_AFTER_KICKOFF_MIN after kickoff and inside the API's 3-day window.
    Without a logged kickoff, the pick date stands in for it (from the next day).
    """
    now = now or datetime.now(timezone.utc)
    ko = _parse(kickoff_utc)
    if ko is None:
        start = datetime(pick_date.year, pick_date.month, pick_date.day, tzinfo=timezone.utc)
        return start + timedelta(days=1) <= now <= start + timedelta(days=SCORES_DAYS_FROM)
    return (ko + timedelta(minutes=SCORES_AFTER_KICKOFF_MIN) <= now
            <= ko + timedelta(days=SCORES_DAYS_FROM) - timedelta(minutes=30))


def _synthetic_id(event_id: str) -> int:
    """Stable NEGATIVE id per Odds API event: never a feed id, never tied with another event."""
    return -int(hashlib.sha1(event_id.encode("utf-8")).hexdigest()[:12], 16)


def as_feed_match(ev: dict, now: datetime | None = None) -> dict | None:
    """
    One /scores event in the by-date feed's shape, so settlement reads it with
    the same code as a feed match. Status: 'Ended' only when the API says
    completed AND both scores are present. 'Live' once kicked off, else
    'Scheduled'. A league match only (see the module docstring).
    """
    home, away = ev.get("home_team"), ev.get("away_team")
    ko = _parse(ev.get("commence_time"))
    if not home or not away or ko is None:
        return None
    goals = {}
    for s in ev.get("scores") or []:
        try:
            goals[s.get("name")] = int(s.get("score"))
        except (TypeError, ValueError):
            continue
    hs, as_ = goals.get(home), goals.get(away)
    now = now or datetime.now(timezone.utc)
    if ev.get("completed") and hs is not None and as_ is not None:
        status = "Ended"
    elif now >= ko:
        status = "Live"
    else:
        status = "Scheduled"
    return {
        "id": _synthetic_id(str(ev.get("id") or f"{home}|{away}|{ko.isoformat()}")),
        "leagueId": None,
        "source": SOURCE,
        "time": _iso_z(ko),
        "timeTS": int(ko.timestamp() * 1000),
        "status": status,
        "home": {"id": None, "name": home, "score": hs if hs is not None else -1},
        "away": {"id": None, "name": away, "score": as_ if as_ is not None else -1},
    }


def score_matches(competition: str) -> list[dict]:
    """
    The competition's last-3-days results as feed-shaped matches (2 credits a
    call, cached SCORES_TTL per sport key). Empty list on any failure.
    """
    key = FALLBACK_SPORT_KEYS.get(competition)
    if not key:
        return []
    now = datetime.now(timezone.utc)
    cached = _scores_cache.get(key)
    if cached and now - cached[0] < SCORES_TTL:
        events = cached[1]
    else:
        events = _get(f"/sports/{key}/scores", {"daysFrom": SCORES_DAYS_FROM},
                      job="football-results scores")
        if events is None:
            return []
        _scores_cache[key] = (now, events)
        log.info("Odds API scores: %d %s event(s) in the last %d days (2 credits)",
                 len(events), competition, SCORES_DAYS_FROM)
    return [m for m in (as_feed_match(ev, now) for ev in events) if m]
