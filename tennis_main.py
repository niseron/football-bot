"""
tennis_main.py — daily ATP/WTA tennis picks pipeline.

Fully separate from the football system (main.py): its own RapidAPI data
source, its own system prompt and model (TENNIS_MODEL, Opus 5.5 only), its own
Google Sheets tab ('Tennis Opus' via tennis_excel_tracker.py), and its own schedule slot (12:30
Europe/Brussels, 30 min after football's daily picks). It imports nothing
from main.py / excel_tracker.py / tracker.py and shares no calibration data
or sheet columns with football.

Delivery is Discord-ONLY. That was once the difference from football, which
also posted to Telegram; since 18 Aug 2026 Telegram is gone repo-wide and every
pipeline is Discord-only (user preference: Discord
is easier to view). A daily overview of every pick goes to the 'tennis-picks'
Discord channel key first, then each pick as an embed to its rank-tier channel,
via discord_bot.py's send_to_discord.

Data source: "Tennis API - ATP WTA ITF" (MatchStat) on RapidAPI — same
RAPIDAPI_KEY as the football API, but the account must be subscribed to this
API separately. Host overridable via TENNIS_RAPIDAPI_HOST.

Run manually:
    python tennis_main.py --now     one-shot: fetch + analyse + post immediately
    python tennis_main.py           start the scheduler (12:30 Europe/Brussels)
"""
import asyncio
import difflib
import json
import logging
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import anthropic
import pytz
import requests
from apscheduler.schedulers.asyncio import AsyncIOScheduler

# card_generator.generate_tennis_picks_card is kept but no longer posted: the
# daily overview embed replaced it in 'tennis-picks' on 19 Dec 2026.
from discord_bot import _EMBED_COLORS, build_pick_embed, send_to_discord
from env_loader import load_env
from tennis_excel_tracker import (
    TENNIS_OPUS_SHEET_NAME,
    calculate_tennis_kelly_stake,
    log_tennis_pick,
    tennis_picks_exist_for_today,
)

load_env()

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
# httpx logs the full request URL at INFO. The Anthropic SDK sends its key as a
# header, but tennis_main is a standalone entry point that never imports
# main.py, so it has to silence httpx itself rather than inherit main's setting.
# "httpx2" is the fork anthropic 1.x moved to; it logs under that name instead.
# urllib3 (under `requests`) logs the request line, `?apiKey=` included, at
# DEBUG. See main.py, corrected 16 Nov 2026.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("urllib3").setLevel(logging.WARNING)
log = logging.getLogger(__name__)

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")

TENNIS_RAPIDAPI_HOST = os.environ.get(
    "TENNIS_RAPIDAPI_HOST", "tennis-api-atp-wta-itf.p.rapidapi.com"
)

ODDS_API_HOST = "https://api.the-odds-api.com/v4"

TOURS = ("atp", "wta")

# Keep API usage and the Claude payload bounded on busy days (Grand Slams can
# have 60+ singles matches per day across both tours).
MAX_FIXTURES_PER_TOUR = 25
MAX_ENRICHED_FIXTURES = 20

# Rank tier split — no fixtures are ever excluded by rank. Picks where BOTH
# players are ranked inside the top TENNIS_RANK_THRESHOLD go to the
# 'tennis-picks' Discord channel; everything else (either player outside the
# threshold, or unranked) goes to 'tennis-picks-lower'. The tier is also
# logged to the Sheet's 'Rank Tier' column so calibration/CLV can eventually
# be reported per tier.
TENNIS_RANK_THRESHOLD = int(os.environ.get("TENNIS_RANK_THRESHOLD", "150"))
TENNIS_TOP_TIER_LABEL = f"Top {TENNIS_RANK_THRESHOLD}"
TENNIS_LOWER_TIER_LABEL = "Lower Ranked"

claude = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

# ── The tennis model: Claude Opus 5.5, the ONLY one (18 Dec 2026) ─────────────
# Opus 5.5 has made every tennis pick since 17 Nov 2026, into 'Tennis Opus'.
# The Sonnet 4.6 path and the TENNIS_MODEL switch were removed on 18 Dec 2026:
# there is no setting that picks another model, and a response that reports any
# other model is refused before a single pick is logged or posted.
# What matters about this model here:
#   * no temperature — any sampling parameter is a 400 on Opus 5.5;
#   * thinking is always on and bills as output; effort is the only control,
#     and its default is 'medium', so it is set explicitly;
#   * thinking blocks come BEFORE the text block — read the first text block,
#     never content[0];
#   * max_tokens covers thinking + answer together, so 2048 would truncate.
# No server-side refusal fallback: a fallback would hand the slate to another
# model and log its picks in the Opus book. A refusal fails the run instead
# (picks-failed alert), which the book can tell apart.
TENNIS_MODEL = "claude-opus-5-5"
TENNIS_OPUS_MAX_TOKENS = 16000
TENNIS_OPUS_EFFORT = "high"


# ── RapidAPI helpers ──────────────────────────────────────────────────────────

def _tennis_headers() -> dict:
    return {
        "x-rapidapi-host": TENNIS_RAPIDAPI_HOST,
        "x-rapidapi-key": os.environ.get("RAPIDAPI_KEY", ""),
    }


def _tennis_get(path: str, params: dict | None = None) -> dict | list | None:
    """GET a tennis API path. None on any error — callers must handle it."""
    try:
        resp = requests.get(
            f"https://{TENNIS_RAPIDAPI_HOST}{path}",
            headers=_tennis_headers(),
            params=params,
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()
    except Exception as exc:
        log.debug("tennis API %s failed: %s", path, exc)
        return None


def _data_list(js: dict | list | None) -> list:
    """The tennis API wraps most list responses in {"data": [...]}; some are bare arrays."""
    if js is None:
        return []
    if isinstance(js, dict):
        return js.get("data", []) or []
    return js


def _tennis_get_paged(path: str, max_pages: int = 30) -> list:
    """
    All items from a paginated tennis endpoint. The fixtures-by-date endpoint
    returns {"data": [10 items], "hasNextPage": true} — a busy day runs to
    25+ pages (250+ fixtures incl. qualifying/juniors), so reading only
    page 1 silently drops >90% of the slate (the bug that hid most picks
    from the results checker until 11 Jul 2026). Follows pages until
    hasNextPage is falsy or max_pages. A failed page gets one retry after a
    short pause (transient RapidAPI throttling was observed truncating a
    whole day to zero mid-run); a second failure stops with a warning so a
    partial slate is still returned.
    """
    items: list = []
    page = 1
    while page <= max_pages:
        js = _tennis_get(path, params={"page": page})
        if js is None:
            time.sleep(2)
            js = _tennis_get(path, params={"page": page})
            if js is None:
                log.warning("tennis API page fetch failed twice — %s page %d "
                            "(returning %d items so far)", path, page, len(items))
                break
        items.extend(_data_list(js))
        if not (isinstance(js, dict) and js.get("hasNextPage")):
            break
        page += 1
        time.sleep(0.5)
    return items


def _is_singles(fixture: dict) -> bool:
    """Doubles fixtures carry paired names ('A. Krajicek/H. Patten') — skip them."""
    p1 = (fixture.get("player1") or {}).get("name", "")
    p2 = (fixture.get("player2") or {}).get("name", "")
    return bool(p1) and bool(p2) and "/" not in p1 and "/" not in p2


def _parse_start(fixture: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(str(fixture.get("date", "")).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


# ── Player rankings (player/profile endpoint — fixtures carry no rank) ───────

_rank_cache: dict[tuple[str, int], int | None] = {}


def _fetch_player_rank(tour: str, player_id: int | None) -> int | None:
    """Current official tour ranking via the player profile endpoint.
    None when unknown/unranked. Cached per (tour, player) within a run."""
    if not player_id:
        return None
    key = (tour, player_id)
    if key not in _rank_cache:
        time.sleep(0.4)
        js = _tennis_get(f"/tennis/v2/{tour}/player/profile/{player_id}")
        info = js.get("data", js) if isinstance(js, dict) else None
        rank = info.get("currentRank") if isinstance(info, dict) else None
        try:
            rank = int(rank)
            _rank_cache[key] = rank if rank > 0 else None
        except (TypeError, ValueError):
            _rank_cache[key] = None
    return _rank_cache[key]


def _fixture_tier(r1: int | None, r2: int | None) -> str:
    """'Top {N}' when BOTH players are ranked inside TENNIS_RANK_THRESHOLD,
    else 'Lower Ranked' (an unranked/unknown player counts as lower)."""
    both_top = (
        r1 is not None and r1 <= TENNIS_RANK_THRESHOLD
        and r2 is not None and r2 <= TENNIS_RANK_THRESHOLD
    )
    return TENNIS_TOP_TIER_LABEL if both_top else TENNIS_LOWER_TIER_LABEL


def _tier_priority(tier: str) -> int:
    """Sort key for tournament importance — lower is better. Real tier strings
    from the API: 'Grand Slam', 'ATP 250', 'WTA 1000', 'Challenger 125',
    'Challenger 75', 'WTA 125', 'ITF Event', 'Future'."""
    t = (tier or "").strip().lower()
    if "grand slam" in t:
        return 0
    if "1000" in t or "masters" in t or "finals" in t:
        return 1
    if "500" in t:
        return 2
    if "250" in t:
        return 3
    if "125" in t:
        return 4
    if "challenger" in t:
        return 5
    if "itf" in t or "future" in t:
        return 7
    return 6  # unknown — above ITF, below anything recognised


def fetch_upcoming_tennis_matches() -> dict[str, list[dict]]:
    """
    Fetch upcoming ATP and WTA singles fixtures for the next 48 hours
    (today + tomorrow UTC). Returns {"ATP": [fixtures], "WTA": [fixtures]}.
    The full paginated slate is fetched, then capped tier-first (see below).
    """
    now = datetime.now(timezone.utc)
    result: dict[str, list[dict]] = {}

    for tour in TOURS:
        fixtures: list[dict] = []
        for offset in range(2):
            if offset > 0 or tour != TOURS[0]:
                time.sleep(1)
            date_str = (now + timedelta(days=offset)).strftime("%Y-%m-%d")
            # Paginated: the full day's slate, not just the first 10 fixtures
            day = _tennis_get_paged(f"/tennis/v2/{tour}/fixtures/{date_str}")
            log.info("Tennis API: fetched %d %s fixtures for %s", len(day), tour.upper(), date_str)
            fixtures.extend(day)

        upcoming = []
        for f in fixtures:
            if not _is_singles(f):
                continue
            if f.get("result") or f.get("live"):
                continue  # finished or in progress
            start = _parse_start(f)
            if start is None or start <= now:
                continue
            upcoming.append(f)

        # Tier-aware cap: the paginated slate is ~200+ fixtures/day, and a
        # plain soonest-first cap fills every slot with early-starting ITF
        # Futures matches while Grand Slam / tour-level fixtures drop out
        # (observed 11 Jul 2026: 20/25 slots went to M15/W15 Rancho Santa Fe
        # and Wimbledon vanished). Sort by tournament tier, then start time.
        for f in upcoming:
            info = _fetch_tournament_info(tour, f.get("tournamentId"))
            f["_tier_prio"] = _tier_priority(info.get("tier", ""))
        upcoming.sort(key=lambda f: (f["_tier_prio"], f.get("date", "")))
        if len(upcoming) > MAX_FIXTURES_PER_TOUR:
            log.info("Capping %s fixtures %d → %d (tier-first)",
                     tour.upper(), len(upcoming), MAX_FIXTURES_PER_TOUR)
            upcoming = upcoming[:MAX_FIXTURES_PER_TOUR]

        # Rankings live on the player profile endpoint, not in fixture data
        for f in upcoming:
            f["_p1_rank"] = _fetch_player_rank(tour, (f.get("player1") or {}).get("id"))
            f["_p2_rank"] = _fetch_player_rank(tour, (f.get("player2") or {}).get("id"))

        if upcoming:
            result[tour.upper()] = upcoming

    return result


# ── Tournament info (name / surface / tier) ──────────────────────────────────

_tournament_cache: dict[tuple[str, int], dict] = {}


def _fetch_tournament_info(tour: str, tournament_id: int | None) -> dict:
    """Return {"tournament", "surface", "tier"} for a tournamentId. Empty strings on failure."""
    empty = {"tournament": "", "surface": "", "tier": ""}
    if not tournament_id:
        return empty
    key = (tour, tournament_id)
    if key not in _tournament_cache:
        time.sleep(0.5)
        js = _tennis_get(f"/tennis/v2/{tour}/tournament/info/{tournament_id}")
        info = js.get("data", js) if isinstance(js, dict) else None
        if isinstance(info, dict):
            _tournament_cache[key] = {
                "tournament": info.get("name", "") or "",
                "surface":    ((info.get("court") or {}).get("name", "")) or "",
                "tier":       info.get("tier", "") or "",
            }
        else:
            _tournament_cache[key] = empty
    return _tournament_cache[key]


def build_tennis_fixture_summary(tour: str, fixture: dict) -> dict:
    p1 = fixture.get("player1") or {}
    p2 = fixture.get("player2") or {}
    summary = {
        "match_id":     fixture.get("id"),
        "player1":      p1.get("name", ""),
        "player2":      p2.get("name", ""),
        "start_utc":    fixture.get("date", ""),
        "player1_id":   p1.get("id"),
        "player2_id":   p2.get("id"),
        "player1_rank": fixture.get("_p1_rank"),
        "player2_rank": fixture.get("_p2_rank"),
    }
    summary.update(_fetch_tournament_info(tour, fixture.get("tournamentId")))
    return summary


# ── Player form & H2H enrichment ─────────────────────────────────────────────

def _fetch_player_recent(tour: str, player_id: int, n: int = 5) -> list[dict]:
    """Last n completed matches for a player (most recent first). Empty on error."""
    if not player_id:
        return []
    return _data_list(_tennis_get(f"/tennis/v2/{tour}/player/past-matches/{player_id}"))[:n]


def _fetch_tennis_h2h(tour: str, p1_id: int, p2_id: int, n: int = 5) -> list[dict]:
    """Last n completed H2H meetings. Empty on error."""
    if not p1_id or not p2_id:
        return []
    return _data_list(_tennis_get(f"/tennis/v2/{tour}/fixtures/h2h/{p1_id}/{p2_id}"))[:n]


def _summarize_tennis_match(match: dict, player_id: int | None = None) -> dict:
    """One completed match as compact context. In archive data player1 is the winner."""
    try:
        p1 = match.get("player1") or {}
        p2 = match.get("player2") or {}
        s: dict = {
            "match": f"{p1.get('name', '?')} def. {p2.get('name', '?')}",
            "score": match.get("result", "") or "?",
        }
        if player_id is not None:
            s["outcome"] = "W" if p1.get("id") == player_id else "L"
        return s
    except Exception:
        return {}


def _form_string(matches: list[dict], player_id: int) -> str:
    """Space-separated W/L string, newest → oldest (API returns most recent first)."""
    out = []
    for m in matches:
        p1 = m.get("player1") or {}
        out.append("W" if p1.get("id") == player_id else "L")
    return " ".join(out)


def enrich_tennis_context(fixtures_by_tour: dict[str, list[dict]]) -> None:
    """
    Mutates each fixture summary in-place with recent form and H2H context.
    All network calls are individually guarded — a failure leaves the fixture
    unchanged and the rest of the job continues. Enrichment stops after
    MAX_ENRICHED_FIXTURES fixtures to bound API usage.
    """
    player_cache: dict[tuple[str, int], list[dict]] = {}
    enriched = 0

    for tour_label, fixtures in fixtures_by_tour.items():
        tour = tour_label.lower()
        for fixture in fixtures:
            if enriched >= MAX_ENRICHED_FIXTURES:
                log.info("Enrichment cap (%d fixtures) reached — remaining fixtures sent bare",
                         MAX_ENRICHED_FIXTURES)
                return
            p1_id = fixture.get("player1_id")
            p2_id = fixture.get("player2_id")
            if not p1_id or not p2_id:
                continue

            try:
                if (tour, p1_id) not in player_cache:
                    time.sleep(0.6)
                    player_cache[(tour, p1_id)] = _fetch_player_recent(tour, p1_id)
                p1_matches = player_cache[(tour, p1_id)]

                if (tour, p2_id) not in player_cache:
                    time.sleep(0.6)
                    player_cache[(tour, p2_id)] = _fetch_player_recent(tour, p2_id)
                p2_matches = player_cache[(tour, p2_id)]

                time.sleep(0.6)
                h2h = _fetch_tennis_h2h(tour, p1_id, p2_id)

                fixture["player1_form"]   = _form_string(p1_matches, p1_id)
                fixture["player2_form"]   = _form_string(p2_matches, p2_id)
                fixture["player1_recent"] = [_summarize_tennis_match(m, p1_id) for m in p1_matches]
                fixture["player2_recent"] = [_summarize_tennis_match(m, p2_id) for m in p2_matches]
                fixture["h2h"]            = [_summarize_tennis_match(m) for m in h2h]

                enriched += 1
                log.info(
                    "Tennis context enriched: %s vs %s | p1=%s p2=%s h2h=%d",
                    fixture["player1"], fixture["player2"],
                    fixture["player1_form"] or "N/A",
                    fixture["player2_form"] or "N/A",
                    len(h2h),
                )
            except Exception as exc:
                log.debug("Tennis enrichment skipped for %s vs %s: %s",
                          fixture.get("player1"), fixture.get("player2"), exc)
                continue


# ── Real odds (The Odds API — dynamic tennis sport keys) ─────────────────────

# ── The Odds API for tennis: PICK-TIME PRICES ON, CLOSING ODDS OFF (17 Nov 2026)
# Tennis made no Odds API calls from 6 Aug to 17 Nov 2026, so every pick settled
# at the model's own estimate and the tab's ROI measured nothing a book would
# pay. Since 17 Nov 2026 the picks run fetches market prices again, once per run
# (one request per active tennis sport key, MAX_TENNIS_ODDS_KEYS_PER_RUN cap,
# 3 units each — ~90-360 units/month), and a pick settles at that price when
# one matched (tennis_excel_tracker.settlement_odds).
#
# Closing-odds polling stays OFF under its own switch: it would cost ~2,000-
# 4,000 units/month, and 7 of the 15 closing prices it took in Jul-Aug 2026 were
# in-play prices (Muchova 1.77 -> 19.03), because the 5-65 min window keys off
# scheduled start times that tennis does not keep. Turning it back on also needs
# the scheduler job re-added in run_all.py.
#
# The picks-run enrichment yields to the monthly reserve
# (usage_tracker.odds_budget_exhausted) — tennis prices are the first thing to
# go when the quota runs low, never football's.
TENNIS_ODDS_API_ENABLED = True         # pick-time market prices
TENNIS_CLOSING_ODDS_ENABLED = False    # tennis_closing_odds.py poller

# The Odds API lists each tennis tournament as its own sport key
# (e.g. tennis_atp_wimbledon, tennis_wta_us_open) that only exists while the
# tournament is in season, so keys are discovered at runtime instead of being
# hardcoded like the football league map.
# At most this many billed /odds requests per picks run (one per active tennis
# sport key; The Odds API lists only tour-level events, ~1-4 active at a time).
MAX_TENNIS_ODDS_KEYS_PER_RUN = 12


def fetch_active_tennis_sport_keys() -> list[str]:
    """Active tennis sport keys from The Odds API. The /sports call is quota-free."""
    if not TENNIS_ODDS_API_ENABLED:
        return []
    api_key = os.environ.get("ODDS_API_KEY")
    if not api_key:
        return []
    try:
        resp = requests.get(f"{ODDS_API_HOST}/sports", params={"apiKey": api_key}, timeout=10)
        resp.raise_for_status()
        return [
            s["key"] for s in resp.json()
            if s.get("group") == "Tennis" and s.get("active") and s.get("key")
        ]
    except Exception as exc:
        # Never str(exc): requests embeds the URL, apiKey included (16 Nov 2026).
        from usage_tracker import describe_odds_api_failure
        log.debug("fetch_active_tennis_sport_keys failed: %s",
                  describe_odds_api_failure(getattr(exc, "response", None), exc))
        return []


def fetch_tennis_odds_events(sport_key: str, job: str = "tennis-picks") -> list[dict] | None:
    """Raw events + bookmaker odds for one tennis sport key. None on failure.

    A failed call goes through usage_tracker.note_odds_api_failure, the same
    handler football uses: status + error_code only (the URL carries the key),
    and a rejected key or exhausted credits alerts 'usage' once a day."""
    if not TENNIS_ODDS_API_ENABLED:
        return None
    api_key = os.environ.get("ODDS_API_KEY")
    if not sport_key or not api_key:
        return None
    from usage_tracker import note_odds_api_failure
    try:
        resp = requests.get(
            f"{ODDS_API_HOST}/sports/{sport_key}/odds",
            params={
                "apiKey": api_key,
                # One region — see the twin comment in main.py. Cost is
                # regions x markets, so "eu" alone bills 3 units, not 6.
                "regions": "eu",
                "markets": "h2h,totals,spreads",
                "oddsFormat": "decimal",
            },
            timeout=10,
        )
    except Exception as exc:
        # Never str(exc): requests embeds the URL, apiKey included (16 Nov 2026).
        note_odds_api_failure(job, exc=exc)
        return None
    if not resp.ok:
        note_odds_api_failure(job, resp=resp)
        return None
    try:
        return resp.json()
    except ValueError as exc:
        note_odds_api_failure(job, exc=exc)
        return None


def parse_tennis_odds_event(event: dict) -> dict:
    """Average bookmaker odds for one event into h2h / totals (games) / spreads (game handicap)."""
    h2h: dict[str, list[float]] = {}
    totals: dict[float, dict[str, list[float]]] = {}
    spreads: dict[float, dict[str, list[float]]] = {}

    for bookmaker in event.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            key = market.get("key")
            for outcome in market.get("outcomes", []):
                name, price, point = outcome.get("name"), outcome.get("price"), outcome.get("point")
                if name is None or price is None:
                    continue
                if key == "h2h":
                    h2h.setdefault(name, []).append(price)
                elif key == "totals" and point is not None:
                    totals.setdefault(point, {}).setdefault(name, []).append(price)
                elif key == "spreads" and point is not None:
                    spreads.setdefault(point, {}).setdefault(name, []).append(price)

    def _avg(prices: list[float]) -> float:
        return round(sum(prices) / len(prices), 2)

    return {
        "home_team": event.get("home_team"),
        "away_team": event.get("away_team"),
        "h2h": {name: _avg(prices) for name, prices in h2h.items()},
        "totals": [
            {"point": pt, **{name: _avg(prices) for name, prices in outcomes.items()}}
            for pt, outcomes in totals.items()
        ],
        "spreads": [
            {"point": pt, **{name: _avg(prices) for name, prices in outcomes.items()}}
            for pt, outcomes in spreads.items()
        ],
    }


def _normalize_player(name: str) -> str:
    name = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    name = re.sub(r"[^a-z0-9 .]", "", name.lower())
    return re.sub(r"\s+", " ", name).strip()


def player_match(a: str, b: str) -> bool:
    """
    Fuzzy-match player names across APIs that abbreviate differently
    ('C. Alcaraz' vs 'Carlos Alcaraz' vs 'Alcaraz Garfia Carlos').
    """
    na, nb = _normalize_player(a), _normalize_player(b)
    if not na or not nb:
        return False
    if na == nb or na in nb or nb in na:
        return True
    if difflib.SequenceMatcher(None, na, nb).ratio() >= 0.72:
        return True
    # Token containment handles reordered/extended names ('Alcaraz Garfia
    # Carlos' vs 'Carlos Alcaraz') and initials ('C. Alcaraz'): every token of
    # the shorter name must appear in the longer one; a single-letter token
    # matches any token sharing its first letter.
    ta = na.replace(".", " ").split()
    tb = nb.replace(".", " ").split()
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if not short:
        return False

    def _tok_in(tok: str, toks: list[str]) -> bool:
        if len(tok) == 1:
            return any(t and t[0] == tok for t in toks)
        return tok in toks

    return all(_tok_in(t, long_) for t in short)


# ── Ranked fixture matching (17 Nov 2026) ─────────────────────────────────────
# ONE matcher for "which fixture is this pick's match?", used by the picks run
# (ranks / rank tier / player ids / start time) and by settlement's fallback.
# Before this the picks run looked fixtures up by EXACT string, and the model
# routinely writes the pair in the other order ('Taylor Fritz vs Thiago Agustin
# Tirante' for the feed's 'Thiago Agustin Tirante vs Taylor Fritz', 5 Aug 2026):
# 88 of 562 picks got no ranks, no player ids and no start time, were routed to
# 'tennis-picks-lower' whatever the ranks (49 were tour-level matches), and 22 of
# them stranded unsettled. Settlement's fallback already accepted either order
# but took the FIRST fuzzy hit in a slate of hundreds; this ranks instead.

FIXTURE_MATCH_MARGIN = 0.05


def _name_score(feed_name: str, query: str) -> float:
    """1.0 exact (after normalisation), 0.5-0.99 fuzzy via player_match, else 0."""
    a, b = _normalize_player(feed_name), _normalize_player(query)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if not player_match(feed_name, query):
        return 0.0
    return 0.5 + 0.49 * difflib.SequenceMatcher(None, a, b).ratio()


def best_fixture_match(p1_q: str, p2_q: str, candidates) -> object | None:
    """
    The candidate whose two players best match (p1_q, p2_q) IN EITHER ORDER.
    `candidates` yields (name1, name2, obj). BOTH players must match; an exact
    pair beats a fuzzy one; two different fixtures scoring within
    FIXTURE_MATCH_MARGIN of each other are refused (None) rather than guessed —
    a wrong fixture hands a pick another match's ranks, ids and result.
    """
    scored: list[tuple[float, tuple[str, str], object]] = []
    for n1, n2, obj in candidates:
        if not n1 or not n2:
            continue
        best = 0.0
        for s1, s2 in ((_name_score(n1, p1_q), _name_score(n2, p2_q)),
                       (_name_score(n1, p2_q), _name_score(n2, p1_q))):
            if s1 > 0 and s2 > 0:
                best = max(best, s1 + s2)
        if best > 0:
            key = tuple(sorted((_normalize_player(n1), _normalize_player(n2))))
            scored.append((best, key, obj))
    if not scored:
        return None
    scored.sort(key=lambda t: -t[0])
    top = scored[0]
    for other in scored[1:]:
        if top[0] - other[0] >= FIXTURE_MATCH_MARGIN:
            break
        if other[1] != top[1]:  # same pair listed twice is not ambiguity
            log.warning("Ambiguous fixture for '%s vs %s': %s / %s — refusing to guess",
                        p1_q, p2_q, " vs ".join(top[1]), " vs ".join(other[1]))
            return None
    return top[2]


def resolve_pick_fixture(match: str, fixtures_by_tour: dict[str, list[dict]]) -> tuple[str, dict] | None:
    """(tour label, fixture summary) for a pick's 'P1 vs P2' string, or None."""
    if " vs " not in (match or ""):
        return None
    p1_q, p2_q = [s.strip() for s in match.split(" vs ", 1)]
    return best_fixture_match(
        p1_q, p2_q,
        ((f.get("player1", ""), f.get("player2", ""), (tour, f))
         for tour, fixtures in fixtures_by_tour.items() for f in fixtures),
    )


_TENNIS_OU_RE = re.compile(r"(over|under)\s*([\d.]+)", re.IGNORECASE)
_TENNIS_AH_RE = re.compile(r"^(.*?)\s*([+-]\d+(?:\.\d+)?)$")


def match_tennis_market_odds(pick: dict, real_odds: dict) -> float | None:
    """
    Match a Claude tennis pick to the corresponding market outcome.
    Set Betting has no market in The Odds API's basic markets → always None.
    """
    bet_type = (pick.get("bet_type") or "").lower()
    selection = (pick.get("pick") or "").strip()

    try:
        if "winner" in bet_type or "moneyline" in bet_type:
            player_part = re.sub(r"\s+(to\s+win|win)$", "", selection, flags=re.IGNORECASE).strip()
            # Ranked, never first-match: both outcome names are scored and a tie
            # is refused — a wrong side pays a favourite at the underdog's price
            scored = sorted(
                ((_name_score(name, player_part), odds)
                 for name, odds in real_odds.get("h2h", {}).items()),
                key=lambda t: -t[0],
            )
            if not scored or scored[0][0] <= 0:
                return None
            if len(scored) > 1 and scored[0][0] - scored[1][0] < FIXTURE_MATCH_MARGIN:
                return None
            return scored[0][1]

        # Handicap must be checked before totals — 'Handicap (games)' also
        # contains the word 'games'.
        if "handicap" in bet_type or "spread" in bet_type:
            m = _TENNIS_AH_RE.match(selection)
            if not m:
                return None
            player_part, line = m.group(1).strip(), float(m.group(2))
            for row in real_odds.get("spreads", []):
                if abs(row.get("point", -999) - line) < 0.01:
                    for name, odds in row.items():
                        if name != "point" and player_match(name, player_part):
                            return odds
            return None

        if "total" in bet_type or "over" in bet_type or "under" in bet_type or "games" in bet_type:
            m = _TENNIS_OU_RE.search(selection) or _TENNIS_OU_RE.search(bet_type)
            if not m:
                return None
            side, line = m.group(1).capitalize(), float(m.group(2))
            for row in real_odds.get("totals", []):
                if abs(row.get("point", -1) - line) < 0.01:
                    return row.get(side)
            return None
    except Exception as exc:
        log.debug("match_tennis_market_odds failed for pick %s: %s", pick.get("match"), exc)
        return None

    return None


def _implied_prob(odds: float) -> float:
    return 1.0 / odds if odds else 0.0


# A matched market price more than this many times the model's estimate (or
# less than 1/this) is treated as a mismatch and dropped — the same 3.0 football
# calibrated (main.SUSPICIOUS_ODDS_RATIO). Settling at a wrong market price is
# worse than settling at the estimate.
TENNIS_SUSPICIOUS_ODDS_RATIO = 3.0


def enrich_tennis_picks_with_real_odds(picks: list[dict]) -> None:
    """
    Mutates each pick in-place with 'market_odds', 'market_prob', and 'value'
    by comparing the model's implied probability against real market odds. A
    pick is flagged as value only when the model's implied probability exceeds
    the market's by at least 5 percentage points. Any failure leaves that pick
    unchanged (it then settles at its estimate).

    Re-enabled 17 Nov 2026 for PICK TIME only (TENNIS_ODDS_API_ENABLED):
    one billed request per active tennis sport key, capped at
    MAX_TENNIS_ODDS_KEYS_PER_RUN, skipped entirely when the monthly reserve is
    reached (usage_tracker.odds_budget_exhausted) so tennis yields to football.
    Events are matched with the ranked matcher, never first-match.
    """
    if not TENNIS_ODDS_API_ENABLED:
        log.info(
            "Tennis Odds API enrichment is disabled (TENNIS_ODDS_API_ENABLED=False) "
            "— %d pick(s) keep estimated odds only", len(picks),
        )
        return
    if not picks:
        return
    try:
        from usage_tracker import odds_budget_exhausted
        if odds_budget_exhausted():
            log.warning("Tennis odds enrichment skipped — Odds API monthly reserve reached; "
                        "%d pick(s) keep estimated odds", len(picks))
            return
    except Exception as exc:
        log.debug("odds reserve check failed (fails open): %s", type(exc).__name__)
    sport_keys = fetch_active_tennis_sport_keys()[:MAX_TENNIS_ODDS_KEYS_PER_RUN]
    if not sport_keys:
        log.info("No active tennis sport keys on The Odds API — estimated odds only")
        return

    events: list[dict] = []
    for key in sport_keys:
        batch = fetch_tennis_odds_events(key)
        if batch:
            events.extend(batch)
    log.info("Tennis odds: %d request(s) over %d active key(s), %d event(s)",
             len(sport_keys), len(sport_keys), len(events))

    matched = 0
    for pick in picks:
        try:
            match = pick.get("match", "")
            if " vs " not in match:
                continue
            p1, p2 = [s.strip() for s in match.split(" vs ", 1)]
            event = best_fixture_match(
                p1, p2,
                ((e.get("home_team", ""), e.get("away_team", ""), e) for e in events),
            )
            if event is None:
                continue

            market_odds = match_tennis_market_odds(pick, parse_tennis_odds_event(event))
            if market_odds is None:
                continue
            est = float(pick["odds"])
            ratio = market_odds / est if est else 0
            if not (1 / TENNIS_SUSPICIOUS_ODDS_RATIO <= ratio <= TENNIS_SUSPICIOUS_ODDS_RATIO):
                log.warning("Tennis market price %.2f vs estimate %.2f for '%s' (%s) — "
                            "ratio %.2f, treated as a mismatch and dropped",
                            market_odds, est, match, pick.get("pick"), ratio)
                continue

            pick["market_odds"] = market_odds
            claude_prob = _implied_prob(est)
            market_prob = _implied_prob(market_odds)
            pick["market_prob"] = round(market_prob * 100, 1)
            pick["value"] = (claude_prob - market_prob) >= 0.05
            matched += 1
        except Exception as exc:
            log.debug("enrich_tennis_picks_with_real_odds skipped a pick: %s", exc)
            continue
    log.info("Tennis odds: market price matched for %d/%d pick(s)", matched, len(picks))


# ── Pick rules (new regime from 17 Nov 2026) ──────────────────────────────────
# Measured on 497 settled picks (10 Jul - 16 Nov 2026): Handicap (games) won
# 38.5% against 58% stated, Total Games 41.7% against 56%, and Match Winner
# picks priced 2.00+ won 36% against 53% stated (29-51, -18.25 units). The
# prompt no longer offers those markets and asks for favourites only; this
# filter enforces it in code as well, because a prompt is a request, not a
# guarantee. The Match Winner price checked is the one that will be PAID —
# the market price when one matched, else the estimate.
TENNIS_ALLOWED_BET_TYPES = ("Match Winner", "Set Betting")
TENNIS_MATCH_WINNER_MAX_ODDS = 2.00


def _canonical_bet_type(bet_type: str) -> str | None:
    bt = (bet_type or "").strip().lower()
    if "winner" in bt or "moneyline" in bt:
        return "Match Winner"
    if bt.startswith("set betting") or bt in ("set score", "correct set score"):
        return "Set Betting"
    return None


def apply_tennis_pick_rules(picks: list[dict]) -> tuple[list[dict], list[tuple[dict, str]]]:
    """(kept, [(dropped pick, reason)]). Never pads: a day can end with fewer
    picks, or none, and that is a correct answer."""
    kept: list[dict] = []
    dropped: list[tuple[dict, str]] = []
    for p in picks:
        bt = _canonical_bet_type(p.get("bet_type", ""))
        if bt not in TENNIS_ALLOWED_BET_TYPES:
            dropped.append((p, f"bet type '{p.get('bet_type')}' is not offered"))
            continue
        if bt == "Match Winner":
            try:
                price = float(p.get("market_odds") or p.get("odds"))
            except (TypeError, ValueError):
                dropped.append((p, "Match Winner pick without a readable price"))
                continue
            if price >= TENNIS_MATCH_WINNER_MAX_ODDS:
                basis = "market" if p.get("market_odds") else "estimated"
                dropped.append((p, f"Match Winner at {price:.2f} ({basis}) — "
                                   f"{TENNIS_MATCH_WINNER_MAX_ODDS:.2f}+ is not taken"))
                continue
        p["bet_type"] = bt
        kept.append(p)
    for p, why in dropped:
        log.info("Tennis rule: dropped '%s — %s' — %s", p.get("match"), p.get("pick"), why)
    return kept, dropped


# ── Claude analysis ───────────────────────────────────────────────────────────

TENNIS_SYSTEM_PROMPT = """You are a professional tennis betting analyst with deep expertise in ATP and WTA
tour-level tennis. You receive upcoming singles fixtures for the next 48 hours and must identify the
top 5 value bets across both tours.

Each fixture may include the following enriched context — use it to sharpen your analysis:
- tournament / surface / tier: the event, its court surface (Hard, Clay, Grass) and level
  (Grand Slam, Masters, ATP 500/250, WTA 1000/500/250).
- player1_rank / player2_rank: the player's CURRENT official tour ranking (null when
  unranked/unknown). This is live data — trust it over any ranking you remember.
- player1_form / player2_form: last 5 results for each player as W/L (newest → oldest).
- player1_recent / player2_recent: score details for those matches ('X def. Y', set scores).
- h2h: previous head-to-head meetings between the two players with scores. In this archive
  data the first-listed player is always the WINNER of that meeting.
When this data is present, weight recent form, head-to-head record, and surface suitability
heavily in your reasoning. Surface is critical in tennis: clay-court specialists, grass-court
servers, and hard-court baseliners can produce very different results against the same opponent.

Your knowledge of player rankings, injuries, retirements, and coaching changes may be outdated —
tennis rosters and form shift week to week. Do NOT cite a player's current ranking, injury status,
or very recent results unless supported by the context provided. Reason from what the data shows:
form strings, H2H record, surface, and tournament level — plus durable traits you are confident of
(serve strength, preferred surface, big-match experience).

Supported bet types (use ONLY these):
- Match Winner — which player wins the match
- Set Betting — exact set score, e.g. '2-0', '2-1' (best of 3) or '3-1' (Grand Slam men)

Do NOT recommend a Match Winner pick at decimal odds of 2.00 or higher: back a player to win the
match only when he or she is the favourite at odds below 2.00. Underdogs and coin-flips are not
picks here.

Since live odds are not provided, use your knowledge of typical tennis market pricing to estimate
realistic decimal odds (e.g. a heavy favourite ~1.20, moderate favourite ~1.55, toss-up ~1.90 each
side, set-betting favourites 2-0 ~2.10).

The "probability" field is your honest estimate of how likely the pick is to win (0-100): what you
actually believe, judged on the evidence alone. Do not derive it from the odds and do not adjust it
to make a pick look better. Your stated probabilities are tracked and scored for calibration over
time: a pick you expect to win 6 times out of 10 is 60, not 75.

For each recommendation output valid JSON with this exact structure:
{
  "picks": [
    {
      "match": "<Player 1 name> vs <Player 2 name>",
      "tour": "<ATP or WTA>",
      "tournament": "<tournament name>",
      "surface": "<Hard / Clay / Grass>",
      "bet_type": "<Match Winner / Set Betting>",
      "pick": "<selection using actual player names — e.g. 'Sinner Win', 'Swiatek 2-0'>",
      "odds": <estimated decimal odds as a number>,
      "probability": <your estimated true probability of this pick winning, as a number from 0 to 100>,
      "confidence": "<High / Medium / Low>",
      "reasoning": "<2-3 sentence rationale covering form, H2H, surface, and value>"
    }
  ]
}

IMPORTANT — pick field naming rules:
- The "match" field must use the exact player names as given in the fixture data.
- NEVER use 'Player 1 Win' or 'Favourite Win' — always the actual player name, e.g. 'Rybakina Win'
- Set Betting format: '<Player> 2-0', '<Player> 2-1', '<Player> 3-0' etc.

Return ONLY the JSON block, no other text."""


def _strip_code_fences(text: str) -> str:
    match = re.search(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return text.strip()


# Deliberately duplicated from main.py rather than imported: tennis_main shares
# no code with the football pipeline, and one alert helper is not worth the
# coupling. See the module docstring.
_MODEL_NAME_RE = re.compile(r"\bclaude[\w.\-]*|\b(?:opus|sonnet|haiku)[\w.\-]*", re.I)
_VENDOR_NAME_RE = re.compile(r"\banthropic\s*", re.I)
_DANGLING_SEP_RE = re.compile(r"([(\[])\s*[,;]\s*")

ALERT_DETAIL_MAX_CHARS = 300


def _notify_tennis_picks_failed(reason: str, detail: str = "") -> None:
    """
    The alert goes to the tennis picks channel, never the football one.

    `detail` carries the underlying error, scrubbed of model names and truncated
    because the channel is subscriber-facing. Added 18 Aug 2026: this was only
    ever called for an unparseable response, so an upstream API failure (an
    exhausted credit balance, 15-18 Aug 2026) logged and returned in silence and
    the outage went unnoticed for three days.
    """
    text = f"⚠️ Tennis picks failed today — {reason}."
    if detail:
        stripped = _VENDOR_NAME_RE.sub("", _MODEL_NAME_RE.sub("the model", detail))
        stripped = _DANGLING_SEP_RE.sub(r"\1", stripped)
        clean = " ".join(stripped.split())
        if len(clean) > ALERT_DETAIL_MAX_CHARS:
            clean = clean[:ALERT_DETAIL_MAX_CHARS] + "…"
        text += f"\nReason: {clean}"
    text += "\nCheck logs."

    if not send_to_discord("tennis-picks", message=text):
        log.error("Could not deliver tennis picks-failed alert to Discord ('tennis-picks')")


def analyse_tennis_with_claude(fixtures_by_tour: dict[str, list[dict]]) -> list[dict]:
    # Strip internal IDs — not useful to Claude
    _STRIP = {"player1_id", "player2_id", "match_id"}
    clean = {
        tour: [{k: v for k, v in f.items() if k not in _STRIP} for f in fixtures]
        for tour, fixtures in fixtures_by_tour.items()
    }
    payload = json.dumps(clean, indent=2, default=str)
    model = TENNIS_MODEL
    message = claude.messages.create(
        model=model,
        max_tokens=TENNIS_OPUS_MAX_TOKENS,
        output_config={"effort": TENNIS_OPUS_EFFORT},
        system=TENNIS_SYSTEM_PROMPT,
        messages=[{"role": "user",
                   "content": f"Upcoming tennis fixtures (next 48 hours):\n\n{payload}"}],
    )
    # Record token usage before the parse below can raise — the call is
    # billed whether or not we manage to read the JSON.
    try:
        from usage_tracker import record_anthropic_usage
        record_anthropic_usage("tennis-picks", message.model, message.usage)
    except Exception as exc:
        log.debug("usage recording skipped: %s", exc)

    # Every tennis pick comes from TENNIS_MODEL. The API names the model that
    # actually answered; anything else fails the run (picks-failed alert)
    # rather than logging another model's picks in the Opus book.
    served = str(getattr(message, "model", "") or "")
    if served != model and not served.startswith(model + "-"):
        raise RuntimeError(f"tennis picks must come from {model}, but the response "
                           f"came from {served or 'an unnamed model'}")

    stop = getattr(message, "stop_reason", None)
    if stop == "refusal":
        raise RuntimeError("the model declined the request (stop_reason=refusal)")
    if stop == "max_tokens":
        log.warning("Tennis response hit max_tokens (%s) — the JSON may be cut short", model)
    # First TEXT block, never content[0]: Opus returns thinking blocks first
    raw = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "").strip()
    log.info("Tennis model response (%s, %d chars):\n%s", model, len(raw), raw)

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        try:
            data = json.loads(_strip_code_fences(raw))
        except json.JSONDecodeError as exc:
            log.error("Claude tennis response is not valid JSON. Full raw response:\n%s", raw)
            # Reason text is relayed verbatim into a Discord alert — keep it
            # free of model names (the log line above keeps the detail).
            _notify_tennis_picks_failed("the analysis returned an unparseable response")
            raise ValueError(f"Could not parse Claude tennis response as JSON: {exc}") from exc

    picks = data.get("picks", [])
    seen: set[tuple] = set()
    deduped: list[dict] = []
    for pick in picks:
        key = (pick.get("match"), pick.get("bet_type"))
        if key not in seen:
            seen.add(key)
            deduped.append(pick)
    return deduped


# ── Discord (tennis is Discord-only — no Telegram) ────────────────────────────

def _discord_tennis_pick_embed(p: dict) -> dict:
    """One tennis pick as a Discord embed; tour/tournament/surface plus the
    players' rankings ('#54 vs #88') render as the author line."""
    context = " | ".join(str(p[k]) for k in ("tour", "tournament", "surface", "ranks") if p.get(k))
    return build_pick_embed(p, context=context)


# ── Daily overview in 'tennis-picks' (19 Dec 2026) ────────────────────────────
# One embed posted FIRST each day, listing every published pick of BOTH tiers,
# one line each, by start time. It replaced the branded PNG card in that channel
# and is that channel's dated heading. No stake, no model or vendor name.

_BRUSSELS = pytz.timezone("Europe/Brussels")  # pytz ships its own tz database
# Same three colours as the pick embeds' stripe (discord_bot._EMBED_COLORS);
# an embed cannot colour text, so each line carries the matching dot.
_CONFIDENCE_DOTS = {"high": "🟢", "medium": "🔵", "low": "🟠"}
_CONFIDENCE_ORDER = ("high", "medium", "low")
_OVERVIEW_MAX_CHARS = 4096  # Discord's embed description limit

# Ported from football's main._notify_no_core_picks: tennis posted nothing at
# all on an empty day before this, and an empty channel reads as a failed run.
TENNIS_NO_PICKS_NOTE = (
    "📋 **No picks today.**\n"
    "Today's fixtures were analysed and none met the bar. Nothing failed."
)
# Picks were made but every one is already on the book from an earlier run
# (the 48-hour window offers a match on two days) — "no picks" would be false.
TENNIS_NO_NEW_PICKS_NOTE = (
    "📋 **No new picks today.**\n"
    "Everything today's fixtures produced is already on the book from an "
    "earlier run."
)


def _pick_start(p: dict) -> datetime | None:
    """The pick's start as an aware UTC datetime; None when absent or unparseable."""
    raw = p.get("start_utc")
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _overview_time(start: datetime | None, today) -> str:
    """'14:00' (Brussels) for a match today, 'Sun 14:00' for one on another
    day — the slate covers 48 hours — and 'TBC' when the start is unknown."""
    if start is None:
        return "TBC"
    local = start.astimezone(_BRUSSELS)
    return local.strftime("%H:%M") if local.date() == today else local.strftime("%a %H:%M")


def build_tennis_overview_embed(picks: list[dict], now: datetime | None = None) -> dict | None:
    """
    The daily overview as a Discord embed: title = dated heading, one line per
    pick — confidence dot, start time (Brussels), match, pick, odds, confidence
    — sorted by start time (unknown starts last, ties in the given order).
    Odds are the same single figure the pick embed shows (market price when
    matched, else the estimate). Stripe colour = the best confidence on the
    list. None for an empty list: the caller posts the no-picks note instead.
    """
    if not picks:
        return None
    now_local = (now or datetime.now(timezone.utc)).astimezone(_BRUSSELS)
    today = now_local.date()

    dated = [(_pick_start(p), i, p) for i, p in enumerate(picks)]
    dated.sort(key=lambda t: (t[0] is None, t[0] or now_local, t[1]))

    lines: list[str] = []
    for start, _i, p in dated:
        confidence = str(p.get("confidence") or "N/A")
        dot = _CONFIDENCE_DOTS.get(confidence.lower(), _CONFIDENCE_DOTS["low"])
        market_odds = p.get("market_odds")
        odds = market_odds if market_odds is not None else p.get("odds", "?")
        lines.append(
            f"{dot} `{_overview_time(start, today)}` **{p.get('match', '?')}** — "
            f"{p.get('pick', '?')} @ {odds} · {confidence}"
        )

    # Never cut a line in half: drop whole lines and say how many.
    description = "\n".join(lines)
    while len(description) > _OVERVIEW_MAX_CHARS and len(lines) > 1:
        lines.pop()
        more = len(dated) - len(lines)
        description = "\n".join(lines) + f"\n…and {more} more"

    present = {str(p.get("confidence") or "").lower() for p in picks}
    best = next((c for c in _CONFIDENCE_ORDER if c in present), "low")
    n = len(picks)
    return {
        "title": f"🎾 Tennis Picks — {now_local:%a %d %b %Y}",
        "color": _EMBED_COLORS[best],
        "description": description,
        "footer": {"text": f"{n} pick{'' if n == 1 else 's'} · start times in Brussels time"},
    }


def post_tennis_overview(picks: list[dict], empty_note: str = TENNIS_NO_PICKS_NOTE) -> bool:
    """Post the day's overview to 'tennis-picks', or `empty_note` (text) when
    there is nothing to list. True when Discord accepted it; never raises."""
    embed = build_tennis_overview_embed(picks)
    if embed is None:
        ok = send_to_discord("tennis-picks", message=empty_note)
    else:
        ok = send_to_discord("tennis-picks", embed=embed)
    if not ok:
        log.error("Could not deliver the tennis daily overview to Discord ('tennis-picks')")
    return ok


def post_tennis_picks_to_discord(picks: list[dict]) -> int:
    """Post the daily overview (every pick, both tiers) to 'tennis-picks'
    FIRST, then each pick as an embed to its rank-tier channel: 'tennis-picks'
    when both players rank inside TENNIS_RANK_THRESHOLD, 'tennis-picks-lower'
    otherwise. Every pick goes to exactly one channel. In 'tennis-picks' the
    overview is the dated heading; 'tennis-picks-lower' keeps its dated text
    header. Returns how many pick embeds Discord accepted (the overview is not
    counted; send_to_discord never raises)."""
    today = datetime.now(timezone.utc).strftime("%d %b %Y")

    by_channel: dict[str, list[dict]] = {}
    for p in picks:
        key = (
            "tennis-picks"
            if p.get("rank_tier") == TENNIS_TOP_TIER_LABEL
            else "tennis-picks-lower"
        )
        by_channel.setdefault(key, []).append(p)
    log.info(
        "Tennis picks by rank tier: %s",
        ", ".join(f"{k}={len(v)}" for k, v in by_channel.items()),
    )

    post_tennis_overview(picks)

    sent = 0
    for key, channel_picks in by_channel.items():
        if key != "tennis-picks":
            send_to_discord(key, message=f"🎾 **Tennis Picks — {today}**")
        for p in channel_picks:
            sent += send_to_discord(key, embed=_discord_tennis_pick_embed(p))
    return sent


# ── Main job ──────────────────────────────────────────────────────────────────

def _fixture_ranks(f: dict) -> str:
    """'#54 vs #88' for the pick embed ('NR' = unranked); '' when neither has a rank."""
    r1, r2 = f.get("player1_rank"), f.get("player2_rank")
    if r1 is None and r2 is None:
        return ""
    fmt = lambda r: f"#{r}" if r is not None else "NR"
    return f"{fmt(r1)} vs {fmt(r2)}"


def _fixture_ids(tour_label: str, f: dict) -> str:
    """'tour:p1Id|p2Id' for the Sheet's 'Player IDs' column — auto-results
    settles each pick with one past-matches call instead of a slate scan."""
    p1_id, p2_id = f.get("player1_id"), f.get("player2_id")
    return f"{tour_label.lower()}:{p1_id}|{p2_id}" if p1_id and p2_id else ""


def attach_fixture_context(pick: dict, fixtures_by_tour: dict[str, list[dict]]) -> bool:
    """
    Resolve the pick's fixture with the ranked matcher and copy its context onto
    the pick: canonical feed-order 'match', ranks, rank tier, player ids, start
    time. Returns False (pick left on the lower tier, no ids — never dropped)
    when no fixture resolves.

    The match string is rewritten to the FEED's order and spelling, so the
    Sheet, the duplicate guard and settlement all key on one form of the name.
    """
    hit = resolve_pick_fixture(pick.get("match", ""), fixtures_by_tour)
    if hit is None:
        log.warning("No fixture resolves for tennis pick '%s' — lower tier, no ids",
                    pick.get("match"))
        pick["ranks"] = ""
        pick["rank_tier"] = TENNIS_LOWER_TIER_LABEL
        pick["player_ids"] = ""
        pick["start_utc"] = ""
        return False
    tour_label, f = hit
    canonical = f"{f['player1']} vs {f['player2']}"
    if canonical != pick.get("match"):
        log.info("Tennis pick '%s' resolved to feed fixture '%s'", pick.get("match"), canonical)
    pick["match"] = canonical
    pick["ranks"] = _fixture_ranks(f)
    pick["rank_tier"] = _fixture_tier(f.get("player1_rank"), f.get("player2_rank"))
    pick["player_ids"] = _fixture_ids(tour_label, f)
    pick["start_utc"] = f.get("start_utc", "") or ""
    return True


async def daily_tennis_picks_job():
    log.info("Starting daily tennis picks job")

    if tennis_picks_exist_for_today():
        log.info("Tennis picks already logged for today — skipping")
        return
    tab = TENNIS_OPUS_SHEET_NAME
    log.info("Tennis model %s → writing to the '%s' tab", TENNIS_MODEL, tab)

    try:
        raw_by_tour = fetch_upcoming_tennis_matches()
    except Exception as exc:
        log.error("Failed to fetch tennis fixtures: %s", exc)
        return

    if not raw_by_tour:
        log.info("No upcoming ATP/WTA fixtures in the next 48 hours — skipping analysis")
        return

    fixtures_by_tour: dict[str, list[dict]] = {}
    for tour_label, fixtures in raw_by_tour.items():
        tour = tour_label.lower()
        fixtures_by_tour[tour_label] = [build_tennis_fixture_summary(tour, f) for f in fixtures]
        log.info("  %s: %d upcoming fixtures", tour_label, len(fixtures))

    try:
        enrich_tennis_context(fixtures_by_tour)
    except Exception as exc:
        log.warning("Tennis context enrichment failed — proceeding without form/H2H: %s", exc)

    try:
        picks = analyse_tennis_with_claude(fixtures_by_tour)
    except Exception as exc:
        # Alert, don't just log: an upstream failure here is a TOTAL outage for
        # the day, and until 18 Aug 2026 this path was silent on every surface.
        # analyse_tennis_with_claude already alerts on an unparseable response,
        # so that case would double-send — but a duplicate alert is a far
        # cheaper failure than no alert at all.
        log.error("Claude tennis analysis failed: %s", exc)
        _notify_tennis_picks_failed("the analysis could not be completed", detail=str(exc))
        try:
            from usage_tracker import alert_anthropic_failure
            alert_anthropic_failure("tennis-picks", exc, TENNIS_MODEL)
        except Exception as inner:
            log.debug("failure alert skipped: %s", inner)
        return

    if not picks:
        log.info("Claude returned no tennis picks today")
        await asyncio.to_thread(post_tennis_overview, [], TENNIS_NO_PICKS_NOTE)
        return

    # Ranked fixture resolution — feed-order match name, ranks, tier, ids, start.
    # Unresolved picks default to the lower tier — never dropped.
    for pick in picks:
        try:
            attach_fixture_context(pick, fixtures_by_tour)
        except Exception as exc:
            log.warning("Tennis fixture resolution failed for '%s' (non-fatal): %s",
                        pick.get("match"), exc)
            pick.setdefault("rank_tier", TENNIS_LOWER_TIER_LABEL)

    try:
        enrich_tennis_picks_with_real_odds(picks)
    except Exception as exc:
        log.warning("Tennis real odds enrichment failed — Claude odds only: %s", exc)

    picks, _dropped = apply_tennis_pick_rules(picks)
    if not picks:
        log.info("No tennis picks left after the pick rules — nothing logged; "
                 "posting the no-picks note")
        await asyncio.to_thread(post_tennis_overview, [], TENNIS_NO_PICKS_NOTE)
        return

    # SIMULATED Kelly staking — same half-Kelly/5%-cap logic as football, but
    # sized against the independent €100 TENNIS_REAL_BANKROLL and tagged SIM
    # everywhere (no real money on tennis until the pipeline is trusted)
    try:
        for pick in picks:
            # Size on the price that will be PAID — market when matched
            kelly = calculate_tennis_kelly_stake(
                pick["bet_type"], float(pick.get("market_odds") or pick["odds"]),
                pick.get("confidence", ""), sheet_name=tab,
            )
            pick["kelly"] = kelly
            stake = float(kelly.get("stake") or 0)
            pick["stake_display"] = (
                f"€{stake:.2f} · SIM" if stake > 0 else "No stake — skip · SIM"
            )
    except Exception as exc:
        log.warning("Tennis Kelly stake calculation failed (picks send without it): %s", exc)

    # Only picks the tracker actually took reach Discord. A pick a guard
    # declined has no row, so it never settles, never reaches the summary and
    # never moves the running total — publishing it anyway would show a
    # subscriber a live bet the book had already closed. Football learned this
    # on 2 Sep 2026; the fixture guard that makes it possible here landed the
    # same day. log_tennis_pick returns True for anything still publishable,
    # including a pick it FAILED to write, so a Sheets outage cannot silently
    # cancel the slate.
    publishable: list[dict] = []
    for pick in picks:
        try:
            claude_prob = pick.get("probability")
            kelly = pick.get("kelly") or {}
            tracked = log_tennis_pick(
                match=pick["match"],
                bet_type=pick["bet_type"],
                pick=pick["pick"],
                odds=float(pick["odds"]),
                confidence=pick.get("confidence", "N/A"),
                claude_prob=float(claude_prob) if claude_prob is not None else None,
                market_prob=pick.get("market_prob"),
                start_time_utc=pick.get("start_utc", ""),
                rank_tier=pick.get("rank_tier", TENNIS_LOWER_TIER_LABEL),
                stake_eur=kelly.get("stake"),
                player_ids=pick.get("player_ids") or None,
                market_odds=pick.get("market_odds"),
                sheet_name=tab,
            )
        except Exception as exc:
            # Unknown outcome — treat as publishable, same fail-open rule.
            log.warning("Failed to log tennis pick: %s", exc)
            tracked = True
        if tracked:
            publishable.append(pick)

    withheld = len(picks) - len(publishable)
    if withheld:
        log.info("Withholding %d untracked tennis pick(s) from Discord "
                 "(not logged, so not published)", withheld)

    if not publishable:
        log.info("No tennis picks left to publish — every pick was already "
                 "tracked from an earlier run; posting the no-new-picks note")
        await asyncio.to_thread(post_tennis_overview, [], TENNIS_NO_NEW_PICKS_NOTE)
        return

    sent = await asyncio.to_thread(post_tennis_picks_to_discord, publishable)
    if sent:
        log.info("Posted %d/%d tennis picks to Discord (tennis-picks / tennis-picks-lower)",
                 sent, len(publishable))
    else:
        log.error(
            "No tennis picks reached Discord — check DISCORD_BOT_TOKEN / "
            "DISCORD_CHANNELS_JSON ('tennis-picks' key)"
        )
    # No PNG card since 19 Dec 2026: the overview posted first by
    # post_tennis_picks_to_discord replaced it. card_generator still has
    # generate_tennis_picks_card for manual use.


# ── Entry point ───────────────────────────────────────────────────────────────

async def main():
    scheduler = AsyncIOScheduler()
    scheduler.add_job(daily_tennis_picks_job, "cron", hour=12, minute=30, timezone="Europe/Brussels")
    scheduler.start()
    log.info("Tennis scheduler started — picks will post daily at 12:30 Europe/Brussels")

    try:
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()


if __name__ == "__main__":
    if "--now" in sys.argv:
        asyncio.run(daily_tennis_picks_job())
    else:
        asyncio.run(main())
