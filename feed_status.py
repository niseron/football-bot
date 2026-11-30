"""
Match status from the RapidAPI football feed — read defensively, in ONE place.

By 01:06 UTC on 30 Nov 2026 `football-get-matches-by-date` replaced the
`status` OBJECT on every match (past and future dates alike) with a bare
STRING, plus a numeric `statusId` beside it:

    before:  "status": {"utcTime": "2026-11-01T20:00:00.000Z", "finished": true,
                        "started": true, "cancelled": false, "awarded": false,
                        "scoreStr": "2 - 1", "reason": {"short": "FT", ...},
                        "halfs": {...}, "aggregatedStr": "3 - 3"}
    after:   "status": "Ended", "statusId": 4,
             "time": "2026-11-30T00:00:00+05:00", "timeTS": 1795978800000

Every `match["status"].get(...)` then raised AttributeError: 'str' object has
no attribute 'get'. Every football settlement poll failed from 01:06 UTC, and
the 30 Nov 12:00 CET slate died in `_is_upcoming` before any analysis.

Vocabulary seen on 23 Nov to 6 Dec (8 dates, 418 matches), checked 30 Nov 2026:

    statusId 2  Scheduled                       (score -1 / -1)
    statusId 3  1st Half, Halftime, 2nd Half    (in play)
    statusId 4  Ended, After ET, After Penalties, AND Postponed

So statusId 4 does NOT mean "finished". A postponed match carries it too, with
a 0-0 score, so reading 4 as finished would settle every bet on a postponed
match as a 0-0. Only an explicit finished STRING counts as finished.

Gone with no replacement: `aggregatedStr`, `halfs` and `reason`. The
`eliminatedTeamId` field is null even on knockout matches, `match-score`
answers "failed", and `match-detail` reports finished=true for matches that have
not kicked off. Settlement therefore cannot tell a single match from the second
leg of a two-legged tie, and `aggregate_known` is False on every new-shape
status. auto_results then refuses to derive a 90-minute margin after extra time
rather than assuming a single match. An assumed single match settles a second
leg as a 90-minute draw.

`match_status()` returns the legacy dict for either shape, so existing rules
(extra_time_played, the stats settle delay, form, kickoff times) read the same
fields they always did. A status it cannot interpret returns `None` from
`known_status()`, and callers skip THAT match and log it once. One bad match never
stops a run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

log = logging.getLogger(__name__)

# Folded (lowercase, single-spaced) status strings. Only these finish a match.
_FINISHED = {
    "ended": ("FT", "Full-Time"),
    "full-time": ("FT", "Full-Time"),
    "ft": ("FT", "Full-Time"),
    "after et": ("AET", "After Extra Time"),
    "aet": ("AET", "After Extra Time"),
    "after extra time": ("AET", "After Extra Time"),
    "after penalties": ("Pen", "After Penalties"),
    "after pens": ("Pen", "After Penalties"),
    "pen": ("Pen", "After Penalties"),
}
_UPCOMING = {"scheduled", "not started"}
_IN_PLAY = {"1st half", "halftime", "half time", "half-time", "2nd half", "extra time",
            "1st extra time", "2nd extra time", "penalties", "break", "live",
            # Seen 30 Nov 2026 (statusId 4) for ~30 min after the final whistle,
            # before 'Ended' / 'After ET' / 'After Penalties'. Deliberately NOT
            # finished: it does not say how the match ended, and reading an
            # extra-time finish as 'Ended' would settle a 120' score as a 90' one.
            # The row waits one poll for the final string instead.
            "just ended"}
# Will not be played as scheduled. Never upcoming, never finished: a bet on one
# stays PENDING for manual handling, exactly as the old `cancelled` flag did.
_CALLED_OFF = {"postponed", "cancelled", "canceled", "abandoned", "suspended",
               "interrupted", "delayed", "awarded", "walkover"}

STATUS_ID_SCHEDULED = 2
STATUS_ID_IN_PLAY = 3

_reported: set = set()


def _fold(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _utc_time(match: dict) -> str:
    """Kickoff as the old `status.utcTime` string ('2026-11-01T20:00:00.000Z'), else ''."""
    ts = match.get("timeTS")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
        try:
            return datetime.fromtimestamp(ts / 1000, tz=timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.000Z")
        except (OverflowError, OSError, ValueError):
            pass
    raw = match.get("time")
    if isinstance(raw, str) and "T" in raw:
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        except ValueError:
            pass
    return ""


def _score_str(match: dict) -> str:
    try:
        h = int((match.get("home") or {}).get("score"))
        a = int((match.get("away") or {}).get("score"))
    except (TypeError, ValueError):
        return ""
    return f"{h} - {a}" if h >= 0 and a >= 0 else ""


def _from_string(match: dict, text: str) -> dict | None:
    folded = _fold(text)
    sid = match.get("statusId")
    base = {
        "utcTime": _utc_time(match),
        "finished": False, "started": False, "cancelled": False, "awarded": False,
        "scoreStr": "",
        # The new shape never carries the aggregate, so a single match and a
        # second leg are indistinguishable. See auto_results._regulation_goal_difference.
        "aggregate_known": False,
        "text": text,
    }
    if folded in _FINISHED:
        short, long_ = _FINISHED[folded]
        base.update(finished=True, started=True, scoreStr=_score_str(match),
                    reason={"short": short, "long": long_})
        if short == "AET":
            # The status string itself says extra time was played.
            base["halfs"] = {"firstExtraHalfStarted": True}
        return base
    if folded in _CALLED_OFF:
        base.update(cancelled=folded != "awarded", awarded=folded == "awarded",
                    reason={"short": text, "long": text})
        return base
    if folded in _IN_PLAY or sid == STATUS_ID_IN_PLAY:
        base.update(started=True, scoreStr=_score_str(match))
        return base
    if folded in _UPCOMING or sid == STATUS_ID_SCHEDULED:
        return base
    return None


def known_status(match) -> dict | None:
    """
    The match's status as the legacy dict, or None when it cannot be read.

    Accepts the pre-30-Nov object (returned as is, with `aggregate_known` True)
    and the new string. None means "do not trust this match either way", so it
    is neither upcoming nor finished.
    """
    if not isinstance(match, dict):
        return None
    raw = match.get("status")
    if isinstance(raw, dict):
        out = dict(raw)
        out.setdefault("aggregate_known", True)
        if not out.get("utcTime"):
            out["utcTime"] = _utc_time(match)
        return out
    if isinstance(raw, str) and raw.strip():
        return _from_string(match, raw)
    return None


def match_status(match, context: str = "feed") -> dict:
    """
    `known_status()`, but an unreadable status comes back as an all-false dict
    (not upcoming, not started, not finished), logged once per match id. For
    readers that only ask yes/no questions of the status.
    """
    st = known_status(match)
    if st is not None:
        return st
    report_unknown(match, context)
    return {"utcTime": _utc_time(match) if isinstance(match, dict) else "",
            "finished": False, "started": False, "cancelled": False, "awarded": False,
            "scoreStr": "", "aggregate_known": False, "unknown": True}


def report_unknown(match, context: str) -> None:
    """Log, once per (context, match id) per process, a status that could not be read."""
    mid = match.get("id") if isinstance(match, dict) else None
    key = (context, mid)
    if key in _reported:
        return
    _reported.add(key)
    raw = match.get("status") if isinstance(match, dict) else None
    sid = match.get("statusId") if isinstance(match, dict) else None
    log.warning("%s: skipping match %s — unreadable status %r (statusId %r)",
                context, mid, raw, sid)


def is_upcoming(match, context: str = "feed") -> bool:
    st = match_status(match, context)
    if st.get("unknown"):
        return False
    return not (st.get("finished") or st.get("started") or st.get("cancelled")
                or st.get("awarded"))


def is_finished(match, context: str = "feed") -> bool:
    """Finished and actually played: never true for a postponed or awarded match."""
    st = match_status(match, context)
    return bool(st.get("finished")) and not st.get("cancelled") and not st.get("awarded")


def readable_matches(matches: list, context: str) -> list:
    """
    `matches` minus any whose status cannot be read, each skipped one logged.
    When EVERY match is dropped the feed changed shape again, so that is logged
    at ERROR. Otherwise it would read downstream as a quiet day with no fixtures.
    """
    kept = [m for m in matches if known_status(m) is not None]
    dropped = len(matches) - len(kept)
    if dropped:
        for m in matches:
            if known_status(m) is None:
                report_unknown(m, context)
        if not kept:
            log.error("%s: ALL %d match(es) have an unreadable status — the feed shape "
                      "has changed; update feed_status.py", context, dropped)
        else:
            log.warning("%s: skipped %d of %d match(es) with an unreadable status",
                        context, dropped, len(matches))
    return kept
