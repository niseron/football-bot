"""
One-off recovery for the 30 Nov 2026 12:00 CET slate, lost when the feed's
`status` turned into a string (see feed_status.py). Nothing from that run was
logged or posted: it died in _is_upcoming before any analysis.

Runs the SAME `main.daily_picks_job` the scheduler runs (Core, Extended and the
Opus shadow, card, embeds, Sheet), with ONE change: the fixture fetch keeps
only matches kicking off at least LEAD_MINUTES after this script starts. 20
minutes is the rule; the extra 10 covers the run itself, since the Opus
shadow delivers ~7 minutes after the start (29 Nov: production at +2 min,
Opus at +6.5 min).

    python _recovery_picks_nov30.py --dry   # list the slate; no Claude, Sheet or Discord
    python _recovery_picks_nov30.py         # live

MUST stay behind the __main__ guard: importing this file must never post.
"""
import asyncio
import logging
import sys
from datetime import datetime, timedelta, timezone

from env_loader import load_env

load_env()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("recovery")

LEAD_MINUTES = 30


def _kickoff(m) -> datetime | None:
    import feed_status
    raw = feed_status.match_status(m, "recovery").get("utcTime") or ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _install_cutoff(start: datetime):
    import main
    cutoff = start + timedelta(minutes=LEAD_MINUTES)
    original = main.fetch_upcoming_matches
    seen: dict = {"kept": [], "dropped": []}

    def fetch_after_cutoff():
        matches = original()
        for m in matches:
            ko = _kickoff(m)
            (seen["kept"] if ko is not None and ko >= cutoff else seen["dropped"]).append(m)
        log.info("Recovery cutoff %s UTC: kept %d of %d feed matches (kickoff >= cutoff)",
                 cutoff.strftime("%H:%M"), len(seen["kept"]), len(matches))
        return list(seen["kept"])

    main.fetch_upcoming_matches = fetch_after_cutoff
    return cutoff, seen, original


def dry(start: datetime) -> None:
    import main
    import feed_status
    cutoff = start + timedelta(minutes=LEAD_MINUTES)
    all_matches = main.fetch_upcoming_matches()
    # Every tracked-competition match in the window, upcoming or not, so the
    # skipped ones can be named.
    real = main._is_upcoming
    main._is_upcoming = lambda m: feed_status.known_status(m) is not None
    try:
        buckets = main.partition_fixtures(all_matches)
    finally:
        main._is_upcoming = real
    by_id = {m.get("id"): m for m in all_matches}
    print(f"\nrun start {start:%H:%M} UTC, cutoff {cutoff:%H:%M} UTC ({LEAD_MINUTES} min)")
    for league, fx in buckets.items():
        print(f"\n{league}")
        for f in sorted(fx, key=lambda f: f["kickoff_utc"]):
            m = by_id.get(f["match_id"], {})
            st = feed_status.match_status(m, "recovery")
            ko = _kickoff(m)
            if ko is not None and ko >= cutoff and main._is_upcoming(m):
                verdict = "INCLUDE"
            elif st.get("started") or st.get("finished"):
                verdict = "skip: already started"
            elif st.get("cancelled"):
                verdict = "skip: " + (st.get("text") or "called off")
            else:
                verdict = "skip: kicks off inside the cutoff"
            print(f"  {f['kickoff_utc'][:16]}Z  {f['home']} vs {f['away']:<28} "
                  f"[{st.get('text') or ('finished' if st.get('finished') else '')}]  {verdict}")


async def live(start: datetime) -> None:
    import main
    cutoff, seen, _ = _install_cutoff(start)
    log.info("Recovery run for the lost 30 Nov 12:00 slate — cutoff %s UTC", cutoff.isoformat())
    await main.daily_picks_job()
    log.info("Recovery run finished at %s UTC", datetime.now(timezone.utc).strftime("%H:%M:%S"))


if __name__ == "__main__":
    t0 = datetime.now(timezone.utc)
    if "--dry" in sys.argv:
        dry(t0)
    else:
        asyncio.run(live(t0))
