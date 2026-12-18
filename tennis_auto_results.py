"""
tennis_auto_results.py — automatic result checker for the TENNIS system.

Mirrors the football auto_results.py structure: scans unsettled rows, fetches
completed matches from the Tennis API, evaluates each bet type, writes
Result/P&L to the row's own tab, and returns the newly settled picks so
run_all.py's tennis_live_results_check can send Discord notifications from the
identical trigger.

Two passes (18 Dec 2026):
  * every 30 minutes — 'Tennis Opus' rows inside LOOKBACK_DAYS. The legacy
    'Tennis Picks' tab takes no new picks, so it never has a row in there.
  * once a day — STRANDED rows, pending and older than the window, in BOTH
    tabs. Each settles only on a certain answer: the meeting in a player's
    past-matches feed, or VOID as not played when both feeds reach back past
    the match day without it. Anything less stays PENDING for the next day.
    This is what keeps the legacy tab's last rows settling until none are left.

Fully independent of the football data path: reads/writes only via
tennis_excel_tracker. Notifications are Discord-ONLY and go through
tennis_result_message(): a 'Tennis Opus' result posts to 'tennis-results'; a
row settled in the legacy history tab is Sheet-only, never announced.

Bet type settlement (units: WIN = odds−1, LOSS = −1, VOID = 0):
- Match Winner     — picked player won the match
- Total Games      — sum of games across all sets vs the line (exact integer
                     line hit = VOID; normal .5 lines never push)
- Set Betting      — exact set score from the picked player's perspective
- Handicap (games) — picked player's games + handicap vs opponent's games
                     (exact zero margin on an integer line = VOID)
- Retirement / walkover / abandoned — VOID for every bet type (conservative;
  bookmaker rules differ — override manually with tennis_update_result.py
  if your book settled differently)

Usage:
    python tennis_auto_results.py       # run once immediately and exit
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta, timezone

from tennis_excel_tracker import (
    TENNIS_OPUS_SHEET_NAME,
    TENNIS_SETTLEMENT_TABS,
    finalize_tennis_workbook,
    get_pending_tennis_picks,
    settlement_pnl,
    update_tennis_row_result,
)
from tennis_main import (
    TOURS,
    _data_list,
    _normalize_player,
    _tennis_get,
    _tennis_get_paged,
    best_fixture_match,
    player_match,
)

log = logging.getLogger(__name__)

LOOKBACK_DAYS = 4  # picks cover fixtures up to 48h out, plus finish-day slack

# Stranded pass: at most once per STRANDED_PASS_INTERVAL per process (and on the
# first poll after a restart). Each stranded row costs at most 2 search + 2
# past-matches calls, so a handful of rows is a few dozen calls a day, and none
# once they are closed. A meeting of the pair within STRANDED_NEARBY_DAYS after
# the expected day blocks the not-played VOID: a postponed match was played.
STRANDED_PASS_INTERVAL = timedelta(hours=24)
STRANDED_NEARBY_DAYS = 7
_last_stranded_pass: datetime | None = None

_fixtures_cache: dict[tuple[str, date], tuple[datetime, list[dict]]] = {}
_CACHE_TTL = timedelta(minutes=30)


# ── Result notification text (sent to Discord 'tennis-results' by run_all.py) ─

def tennis_result_message(r: dict) -> str | None:
    """The ONE place that decides whether a settled tennis row is announced:
    the 'tennis-results' text for a 'Tennis Opus' row, None for anything else.
    The legacy 'Tennis Picks' tab is history; its late settlements are written
    to the Sheet and never posted (18 Dec 2026)."""
    if r.get("tab") != TENNIS_OPUS_SHEET_NAME:
        return None
    return _format_tennis_result_notification(r)


def _format_tennis_result_notification(r: dict) -> str:
    _EMOJI  = {"WIN": "✅", "LOSS": "❌", "VOID": "⬜"}
    emoji   = _EMOJI.get(r["result"], "⬜")
    pnl_str = f"+{r['pnl']:.2f}" if r["pnl"] >= 0 else f"{r['pnl']:.2f}"
    return (
        f"🎾 {emoji} {r['result']} — {r['match']}\n"
        f"Bet: {r['bet_type']} | Odds: {r['odds']:.2f}\n"
        f"Pick: {r['pick']}\n"
        f"Result: {r['score_desc']}\n"
        f"P&L: {pnl_str} units"
    )


# ── Tennis API fetch ─────────────────────────────────────────────────────────

def _fetch_day_fixtures(tour: str, dt: date) -> list[dict]:
    """
    Cached, PAGINATED fixtures-by-date for one tour/day — the full slate
    (~130 fixtures / 13 pages on a busy day), used to locate a pick's fixture
    and its player IDs. This endpoint is schedule-only: it never carries a
    result field, so settling happens via _find_past_match() below.
    A finished day's fixture list never changes, so past dates are cached for
    the process lifetime; only today/future entries expire on the 30-min TTL.
    """
    key = (tour, dt)
    now = datetime.now()
    if key in _fixtures_cache:
        fetched_at, fixtures = _fixtures_cache[key]
        if dt < date.today() or now - fetched_at < _CACHE_TTL:
            return fixtures
    time.sleep(1)
    fixtures = _tennis_get_paged(f"/tennis/v2/{tour}/fixtures/{dt.strftime('%Y-%m-%d')}")
    _fixtures_cache[key] = (now, fixtures)
    log.info("  Tennis API: fetched %d %s fixtures for %s", len(fixtures), tour.upper(), dt)
    return fixtures


# ── Finished-match record (past-matches endpoint) ────────────────────────────

# Per-run cache — cleared at the start of every run_tennis_auto_results so a
# long-lived process never serves stale feeds (players add matches daily)
_past_matches_cache: dict[tuple[str, int], list[dict]] = {}


def _fetch_past_matches(tour: str, player_id: int) -> list[dict]:
    key = (tour, player_id)
    if key not in _past_matches_cache:
        time.sleep(1)
        _past_matches_cache[key] = _data_list(
            _tennis_get(f"/tennis/v2/{tour}/player/past-matches/{player_id}")
        )
    return _past_matches_cache[key]


def _find_past_match_by_ids(
    tour: str, p1_id: int, p2_id: int, date_strs: set[str]
) -> dict | None:
    """
    The finished-match record for a player pair, from either player's
    past-matches feed. Unlike fixtures-by-date, these entries DO carry
    'result' ("6-1 6-0", from the entry's own player1 perspective),
    'match_winner' (winner's player id) and 'result_type' ("completed" /
    retirement-style values). Matched by both player ids plus the UTC
    calendar day (date_strs, ISO 'YYYY-MM-DD'), so an earlier meeting
    between the same players can't be mistaken for this one. Checks the
    second player's feed as a fallback in case one feed is short or stale.
    """
    for pid, opponent in ((p1_id, p2_id), (p2_id, p1_id)):
        for m in _fetch_past_matches(tour, pid):
            ids = {m.get("player1Id"), m.get("player2Id")}
            if pid in ids and opponent in ids and str(m.get("date", ""))[:10] in date_strs:
                return m
    return None


def _find_past_match(tour: str, fixture: dict) -> dict | None:
    """Finished-match record for a fixture located in the day's slate."""
    p1_id  = (fixture.get("player1") or {}).get("id") or fixture.get("player1Id")
    p2_id  = (fixture.get("player2") or {}).get("id") or fixture.get("player2Id")
    f_date = str(fixture.get("date", ""))[:10]
    if not p1_id or not p2_id or not f_date:
        return None
    return _find_past_match_by_ids(tour, p1_id, p2_id, {f_date})


def _parse_player_ids(ids_str: str) -> tuple[str, int, int] | None:
    """'atp:4110|32633' -> ('atp', 4110, 32633); None when absent/malformed."""
    try:
        tour_part, ids_part = ids_str.split(":", 1)
        p1_s, p2_s = ids_part.split("|", 1)
        tour = tour_part.strip().lower()
        if tour not in TOURS:
            return None
        return tour, int(p1_s), int(p2_s)
    except (ValueError, AttributeError):
        return None


def _candidate_dates(p: dict) -> list[date]:
    """Days the pick's match could appear on: start date (+1 for overnight finishes)."""
    start_utc = p.get("start_utc", "")
    if start_utc:
        try:
            start = datetime.fromisoformat(str(start_utc).replace("Z", "+00:00"))
            return [start.date(), start.date() + timedelta(days=1)]
        except (ValueError, TypeError):
            pass
    return [p["date"], p["date"] + timedelta(days=1), p["date"] + timedelta(days=2)]


def _find_fixture(fixtures: list[dict], p1_q: str, p2_q: str) -> dict | None:
    """The fixture whose two players best match the pick's, in either order —
    the SAME ranked matcher the picks run uses (tennis_main.best_fixture_match):
    exact beats fuzzy, ambiguity refuses. It used to take the first fuzzy hit
    in a slate of hundreds."""
    return best_fixture_match(
        p1_q, p2_q,
        (((f.get("player1") or {}).get("name", ""),
          (f.get("player2") or {}).get("name", ""), f) for f in fixtures),
    )


# ── Score parsing & bet evaluation ───────────────────────────────────────────

_PAREN_RE = re.compile(r"\([^)]*\)")           # tiebreak details: 7-6(4)
_SET_RE   = re.compile(r"(\d+)-(\d+)")
_RET_RE   = re.compile(r"\b(ret\.?|retired|w/?o\.?|walkover|def\.|abd\.?|abandoned)", re.IGNORECASE)
_OU_RE    = re.compile(r"(over|under)\s*([\d.]+)", re.IGNORECASE)
_HC_RE    = re.compile(r"^(.*?)\s*([+-]\d+(?:\.\d+)?)$")
_SETS_RE  = re.compile(r"^(.*?)\s*(\d+)\s*-\s*(\d+)$")
_WIN_SUFFIX_RE = re.compile(r"\s+(to\s+win|win)$", re.IGNORECASE)


def _parse_sets(result_str: str) -> list[tuple[int, int]]:
    """Set scores as (side1_games, side2_games) tuples, tiebreak details stripped."""
    return [(int(a), int(b)) for a, b in _SET_RE.findall(_PAREN_RE.sub("", result_str or ""))]


def _picked_side(pick_name: str, p1_name: str, p2_name: str) -> int | None:
    """1 or 2 for which side the picked player is; None if ambiguous/unmatched."""
    is1 = player_match(p1_name, pick_name)
    is2 = player_match(p2_name, pick_name)
    if is1 == is2:
        return None
    return 1 if is1 else 2


def evaluate_tennis_pick(
    bet_type: str,
    pick: str,
    p1_name: str,
    p2_name: str,
    result_str: str,
) -> str:
    """
    Return WIN, LOSS, VOID, or PENDING (unrecognised bet type / data missing).
    p1_name/p2_name and result_str are from the fixture (result is from
    side 1's perspective). Retirements/walkovers settle everything as VOID.
    """
    bt = bet_type.lower()
    pk = pick.strip()

    sets = _parse_sets(result_str)
    if not sets:
        return "PENDING"

    if _RET_RE.search(result_str):
        return "VOID"

    sets1 = sum(1 for a, b in sets if a > b)
    sets2 = sum(1 for a, b in sets if b > a)
    if sets1 == sets2:
        return "PENDING"  # can't determine a winner — leave for manual review
    games1 = sum(a for a, _ in sets)
    games2 = sum(b for _, b in sets)

    # ── Match Winner ─────────────────────────────────────────────────────────
    if "winner" in bt or "moneyline" in bt:
        side = _picked_side(_WIN_SUFFIX_RE.sub("", pk), p1_name, p2_name)
        if side is None:
            return "PENDING"
        won = (side == 1 and sets1 > sets2) or (side == 2 and sets2 > sets1)
        return "WIN" if won else "LOSS"

    # ── Handicap (games) — before totals: 'Handicap (games)' contains 'games' ─
    if "handicap" in bt or "spread" in bt:
        m = _HC_RE.match(pk)
        if not m:
            return "PENDING"
        side = _picked_side(m.group(1).strip(), p1_name, p2_name)
        if side is None:
            return "PENDING"
        hc = float(m.group(2))
        margin = (games1 - games2 if side == 1 else games2 - games1) + hc
        if margin > 0:
            return "WIN"
        if margin < 0:
            return "LOSS"
        return "VOID"

    # ── Total Games Over/Under ───────────────────────────────────────────────
    if "total" in bt or "over" in bt or "under" in bt or "games" in bt:
        m = _OU_RE.search(pk) or _OU_RE.search(bt)
        if not m:
            return "PENDING"
        side_word, line = m.group(1).lower(), float(m.group(2))
        total = games1 + games2
        if total == line:
            return "VOID"
        if side_word == "over":
            return "WIN" if total > line else "LOSS"
        return "WIN" if total < line else "LOSS"

    # ── Set Betting (exact set score, picked player's perspective) ───────────
    if "set" in bt:
        m = _SETS_RE.match(pk)
        if not m:
            return "PENDING"
        side = _picked_side(m.group(1).strip(), p1_name, p2_name)
        if side is None:
            return "PENDING"
        want_won, want_lost = int(m.group(2)), int(m.group(3))
        got_won, got_lost = (sets1, sets2) if side == 1 else (sets2, sets1)
        return "WIN" if (got_won, got_lost) == (want_won, want_lost) else "LOSS"

    log.warning("evaluate_tennis_pick: unhandled bet_type='%s' pick='%s'", bet_type, pick)
    return "PENDING"


def _score_description(p1_name: str, p2_name: str, result_str: str) -> str:
    sets = _parse_sets(result_str)
    if not sets:
        return result_str or "?"
    if _RET_RE.search(result_str):
        return f"{result_str} (retirement/walkover — settled VOID)"
    sets1 = sum(1 for a, b in sets if a > b)
    sets2 = sum(1 for a, b in sets if b > a)
    winner = p1_name if sets1 > sets2 else p2_name
    games = f"{sum(a for a, _ in sets)}-{sum(b for _, b in sets)} games"
    return f"{winner} won {result_str} ({games})"


# ── Core checker ─────────────────────────────────────────────────────────────

def run_tennis_auto_results(lookback_days: int = LOOKBACK_DAYS) -> tuple[dict, list[dict]]:
    """
    Settle 'Tennis Opus' rows inside the lookback window, then — at most once
    per STRANDED_PASS_INTERVAL — the stranded rows of BOTH tabs (see the module
    docstring). Returns (stats_dict, list_of_newly_resolved_picks) — the same
    contract as football's run_auto_results; each resolved pick carries its
    'tab', and run_all announces it only through tennis_result_message().
    """
    global _last_stranded_pass
    stats = {"checked": 0, "updated": 0, "not_finished": 0, "no_match": 0, "errors": 0,
             "stranded_checked": 0}
    resolved: list[dict] = []
    _past_matches_cache.clear()   # players add matches daily — never serve a stale feed
    _settle_tennis_tab(TENNIS_OPUS_SHEET_NAME, lookback_days, stats, resolved)

    now = datetime.now(timezone.utc)
    if _last_stranded_pass is None or now - _last_stranded_pass >= STRANDED_PASS_INTERVAL:
        for tab in TENNIS_SETTLEMENT_TABS:
            _settle_stranded_rows(tab, lookback_days, stats, resolved)
        _last_stranded_pass = now
    return stats, resolved


# ── Stranded rows: pending past the window (once a day, both tabs) ───────────

def _search_player_id(name: str) -> tuple[str, int] | None:
    """(tour, id) for a player via the API's search, on an EXACT name match
    (after normalisation) only. None when absent, or when the name maps to
    more than one player — a wrong id would settle the row off another match."""
    time.sleep(1)
    js = _tennis_get("/tennis/v2/search", params={"search": name})
    if not isinstance(js, dict):
        return None
    want = _normalize_player(name)
    hits: set[tuple[str, int]] = set()
    for cat in js.get("data") or []:
        category = str(cat.get("category", ""))
        if not category.startswith("player_"):
            continue
        tour = category.split("_", 1)[1]
        if tour not in TOURS:
            continue
        for r in cat.get("result") or []:
            if r.get("id") and _normalize_player(r.get("name", "")) == want:
                hits.add((tour, int(r["id"])))
    return next(iter(hits)) if len(hits) == 1 else None


def _feed_dates(matches: list[dict]) -> list[str]:
    return [d for d in (str(m.get("date", ""))[:10] for m in matches) if d]


def _stranded_verdict(p: dict) -> tuple[str, str, str] | None:
    """(result, score description, Settlement Note) for one stranded row when
    the answer is CERTAIN, else None (logged) and the row stays PENDING."""
    match = p["match"]
    if " vs " not in match:
        log.warning("Stranded tennis row '%s' — cannot parse the match name", match)
        return None
    n1, n2 = (s.strip() for s in match.split(" vs ", 1))
    today = datetime.now(timezone.utc).strftime("%d %b %Y")
    picked_on = p["date"].strftime("%d-%b-%Y")

    ids = _parse_player_ids(p.get("player_ids") or "")
    source = "stored player ids"
    if ids is None:
        a, b = _search_player_id(n1), _search_player_id(n2)
        if a is None or b is None or a[0] != b[0]:
            log.info("Stranded tennis row '%s' (%s) — no unambiguous player ids for both "
                     "names; stays PENDING", match, picked_on)
            return None
        ids, source = (a[0], a[1], b[1]), "player ids from the API's player search"
    tour, id1, id2 = ids

    days = sorted(_candidate_dates(p))
    past = _find_past_match_by_ids(tour, id1, id2, {d.isoformat() for d in days})
    if past is not None:
        result_str = (past.get("result") or "").strip()
        result_type = str(past.get("result_type") or "").strip().lower()
        p1_name = (past.get("player1") or {}).get("name", n1)
        p2_name = (past.get("player2") or {}).get("name", n2)
        played_on = str(past.get("date", ""))[:10]
        if result_type and result_type != "completed":
            result = "VOID"
            desc = f"{result_str or '(no score)'} ({result_type} — settled VOID)"
        elif not result_str:
            log.info("Stranded tennis row '%s' — meeting found without a score; stays PENDING", match)
            return None
        else:
            result = evaluate_tennis_pick(p["bet_type"], p["pick"], p1_name, p2_name, result_str)
            if result == "PENDING":
                log.warning("Stranded tennis row '%s' — could not evaluate bet_type='%s' "
                            "pick='%s' on '%s'; stays PENDING", match, p["bet_type"],
                            p["pick"], result_str)
                return None
            desc = _score_description(p1_name, p2_name, result_str)
        note = (f"Settled {today}, after the {LOOKBACK_DAYS}-day window ({source}): "
                f"{p1_name} vs {p2_name} {result_str or result_type} on {played_on}, from the feed.")
        return result, f"{desc} (pick of {picked_on})", note

    # Not on the expected days. VOID as not played only when that is PROVEN.
    feeds = [_fetch_past_matches(tour, id1), _fetch_past_matches(tour, id2)]
    dates = [_feed_dates(f) for f in feeds]
    if not dates[0] or not dates[1]:
        log.info("Stranded tennis row '%s' — a player's past-matches feed is empty; "
                 "stays PENDING", match)
        return None
    first = days[0].isoformat()
    window_end = (days[0] + timedelta(days=STRANDED_NEARBY_DAYS)).isoformat()
    nearby = sorted({
        str(m.get("date", ""))[:10] for f in feeds for m in f
        if {id1, id2} <= {m.get("player1Id"), m.get("player2Id")}
        and first <= str(m.get("date", ""))[:10] <= window_end
    })
    if nearby:
        log.warning("Stranded tennis row '%s' (%s) — the pair met on %s, off the expected "
                    "day(s); stays PENDING for a manual settlement", match, picked_on,
                    ", ".join(nearby))
        return None
    reach = max(min(d) for d in dates)
    if reach >= first:
        log.info("Stranded tennis row '%s' — the feeds only reach back to %s, not past %s; "
                 "stays PENDING", match, reach, first)
        return None
    note = (f"VOID {today} — not played: neither player's past-matches feed (reaching "
            f"back to {reach}) lists this meeting ({source}).")
    return ("VOID",
            f"not played — neither player's match record lists it (pick of {picked_on}; settled VOID)",
            note)


def _settle_stranded_rows(tab: str, lookback_days: int, stats: dict,
                          resolved: list[dict]) -> None:
    """Settle this tab's stranded rows that have a certain answer."""
    pending = get_pending_tennis_picks(lookback_days, sheet_name=tab, stranded=True)
    if not pending:
        log.info("No stranded tennis rows in '%s'.", tab)
        return
    log.info("Checking %d stranded tennis row(s) in '%s' (pending, older than %d days).",
             len(pending), tab, lookback_days)
    written = 0
    for p in pending:
        stats["stranded_checked"] += 1
        try:
            verdict = _stranded_verdict(p)
        except Exception as exc:
            log.warning("Stranded tennis row '%s' — check failed (%s); stays PENDING",
                        p.get("match"), exc)
            stats["errors"] += 1
            continue
        if verdict is None:
            continue
        result, score_desc, note = verdict
        pnl = settlement_pnl(result, p["odds"])
        # Same gate as the 30-minute pass: never report a settlement not written
        if not update_tennis_row_result(p["sheet_row"], result, pnl, sheet_name=tab, note=note):
            log.error("Stranded %s [%s→%s] — Sheets write FAILED, left PENDING and NOT "
                      "reported settled", p["match"], p["pick"], result)
            stats["errors"] += 1
            continue
        stats["updated"] += 1
        written += 1
        log.info("Stranded %s [%s→%s] in '%s' — %s", p["match"], p["pick"], result, tab, note)
        resolved.append({
            "tab":        tab,
            "match":      p["match"],
            "bet_type":   p["bet_type"],
            "pick":       p["pick"],
            "odds":       p["odds"],
            "result":     result,
            "pnl":        pnl,
            "score_desc": score_desc,
        })
    if written:
        finalize_tennis_workbook(tab)


def _settle_tennis_tab(tab: str, lookback_days: int, stats: dict, resolved: list[dict]) -> None:
    """Settle one tab's pending rows into `stats` / `resolved`."""
    pending = get_pending_tennis_picks(lookback_days, sheet_name=tab)
    if not pending:
        log.info("No pending tennis picks in '%s' within the lookback window.", tab)
        return

    log.info("Found %d pending tennis pick(s) to check in '%s'.", len(pending), tab)
    updated_before = stats["updated"]
    now = datetime.now(timezone.utc)

    for p in pending:
        stats["checked"] += 1
        match = p["match"]

        if " vs " not in match:
            log.warning("Cannot parse tennis match name '%s'", match)
            stats["errors"] += 1
            continue
        p1_q, p2_q = [s.strip() for s in match.split(" vs ", 1)]

        # Skip fixtures that can't have finished yet (start time still ahead)
        start_utc = p.get("start_utc", "")
        if start_utc:
            try:
                start = datetime.fromisoformat(str(start_utc).replace("Z", "+00:00"))
                if start.tzinfo is None:
                    start = start.replace(tzinfo=timezone.utc)
                if start > now:
                    stats["not_finished"] += 1
                    continue
            except (ValueError, TypeError):
                pass

        # Primary path: player ids logged at pick time ('tour:p1|p2') settle
        # with a single past-matches call per pick — no slate scanning
        past = None
        parsed_ids = _parse_player_ids(p.get("player_ids") or "")
        if parsed_ids is not None:
            id_tour, pid1, pid2 = parsed_ids
            date_strs = {d.isoformat() for d in _candidate_dates(p)}
            past = _find_past_match_by_ids(id_tour, pid1, pid2, date_strs)
            if past is None:
                log.info("'%s' — match not finished yet", match)
                stats["not_finished"] += 1
                continue
        else:
            # Fallback for rows logged before the 'Player IDs' column existed:
            # locate the fixture in the day's full paginated slate to recover
            # the player ids, then resolve via past-matches. (The slate is
            # schedule-only — it never carries results.)
            fixture    = None
            found_tour = None
            for dt in _candidate_dates(p):
                if dt > date.today() + timedelta(days=1):
                    continue
                for tour in TOURS:
                    try:
                        fixture = _find_fixture(_fetch_day_fixtures(tour, dt), p1_q, p2_q)
                    except Exception as exc:
                        log.error("  Tennis API fetch failed for %s/%s: %s", tour, dt, exc)
                        continue
                    if fixture:
                        found_tour = tour
                        break
                if fixture:
                    break

            if fixture is None:
                log.info("'%s' — not found in Tennis API yet", match)
                stats["no_match"] += 1
                continue

            past = _find_past_match(found_tour, fixture)
            if past is None:
                log.info("'%s' — match not finished yet", match)
                stats["not_finished"] += 1
                continue

        result_str  = (past.get("result") or "").strip()
        result_type = str(past.get("result_type") or "").strip().lower()
        # Names from the past-match entry itself — its result string is from
        # the ENTRY's player1 perspective, which may be flipped vs the fixture
        p1_name = (past.get("player1") or {}).get("name", p1_q)
        p2_name = (past.get("player2") or {}).get("name", p2_q)

        if result_type and result_type != "completed":
            # Retirement / walkover / abandoned — settles VOID by design
            result = "VOID"
        elif not result_str:
            log.info("'%s' — match not finished yet", match)
            stats["not_finished"] += 1
            continue
        else:
            result = evaluate_tennis_pick(p["bet_type"], p["pick"], p1_name, p2_name, result_str)

        if result == "PENDING":
            log.warning("Could not evaluate tennis bet_type='%s' pick='%s' result='%s'",
                        p["bet_type"], p["pick"], result_str)
            stats["errors"] += 1
            continue

        odds = p["odds"]
        if result == "WIN":
            pnl = round(odds - 1, 2)
        elif result == "LOSS":
            pnl = -1.0
        else:
            pnl = 0.0

        # Gate on the write. Before 13 Aug 2026 this call's return was ignored,
        # so a failed Sheets write still counted as updated and still appended
        # to `resolved` — which run_all posts to 'tennis-results'. The row stayed
        # PENDING while Discord said it had settled, and it then aged out of the
        # lookback window unnoticed. A failed write now leaves the row PENDING
        # (so the next 30-minute cycle retries it) and announces nothing.
        if not update_tennis_row_result(p["sheet_row"], result, pnl, sheet_name=tab):
            log.error(
                "%s [%s→%s] — Sheets write FAILED, leaving PENDING for the next "
                "cycle and NOT reporting it settled", match, p["pick"], result,
            )
            stats["errors"] += 1
            continue

        stats["updated"] += 1

        if result_type and result_type != "completed":
            score_desc = f"{result_str or '(no score)'} ({result_type} — settled VOID)"
        else:
            score_desc = _score_description(p1_name, p2_name, result_str)
        log.info("%s [%s→%s]  %s  P&L %+.2f", match, p["pick"], result, result_str, pnl)

        resolved.append({
            "tab":        tab,
            "match":      match,
            "bet_type":   p["bet_type"],
            "pick":       p["pick"],
            "odds":       odds,
            "result":     result,
            "pnl":        pnl,
            "score_desc": score_desc,
        })

    written = stats["updated"] - updated_before
    if written:
        log.info("'%s' updated — %d row(s) written.", tab, written)
        # Rebuild this tab's running P&L / simulated bankroll columns and its
        # summary tab once per run — mirrors football's finalize_workbook()
        finalize_tennis_workbook(tab)
    else:
        log.info("No tennis changes in '%s'.", tab)


if __name__ == "__main__":
    from env_loader import load_env

    load_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stats, resolved = run_tennis_auto_results()
    print(f"\n  Checked     : {stats['checked']}")
    print(f"  Updated     : {stats['updated']}")
    print(f"  Not finished: {stats['not_finished']}")
    print(f"  No API match: {stats['no_match']}")
    print(f"  Errors      : {stats['errors']}")
    print(f"  Stranded    : {stats['stranded_checked']} checked")
    for r in resolved:
        print(f"\n[{r['tab']}]\n{_format_tennis_result_notification(r)}")
