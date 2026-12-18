"""Single entry point for Railway.

Football jobs: daily picks, live result checks, closing odds, weekly summary.
Tennis jobs:   daily tennis picks, tennis live result checks.

Tennis has NO closing-odds job (tennis_main.TENNIS_CLOSING_ODDS_ENABLED is off;
pick-time tennis prices came back on 17 Nov 2026). Football keeps its
closing-odds poller unchanged.

The tennis jobs are a fully separate system (tennis_main / tennis_excel_tracker /
tennis_closing_odds / tennis_calibration): they share this process and scheduler
but no data paths, sheet tabs, calibration samples, or request budgets with the
football jobs.
"""
import asyncio
import logging
import threading
from datetime import datetime, timedelta, timezone

from env_loader import load_env

load_env()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from auto_results import (
    _format_pending_notification,
    result_notification,
    run_auto_results,
)
from closing_odds import run_closing_odds_check
from discord_bot import send_to_discord
from main import daily_picks_job
from tennis_auto_results import (
    run_tennis_auto_results,
    tennis_result_message,
)
from tennis_main import daily_tennis_picks_job
from tracker import init_db
from usage_tracker import post_daily_summary as post_usage_summary
from weekly_summary import post_weekly_summary

_notified: set[tuple] = set()
_tennis_notified: set[tuple] = set()


async def live_results_check() -> None:
    log.info("Running live results check...")
    try:
        stats, resolved = await asyncio.to_thread(run_auto_results, 2)
    except Exception as exc:
        # Alerted since 4 Nov 2026: this ERROR line was the ONLY trace of the
        # 3-4 Nov feed change, which failed every poll for ~21 hours. Deduped
        # per day inside alert_job_failure, so 48 failed polls post one alert.
        log.error("Live results check failed: %s", exc)
        try:
            from usage_tracker import alert_job_failure
            await asyncio.to_thread(alert_job_failure, "football-results", exc)
        except Exception as inner:
            log.error("Could not raise the results job-failure alert: %s", inner)
        return
    # One dedup set for both tiers, keyed the same way as before: a fixture
    # carries at most one open bet, so the key is unique across tiers and a
    # row can never be announced twice whichever channel it lands in. Routing
    # is result_notification's call — Core → 'results-cards' with P&L,
    # Extended → 'extended-results' with the verdict and score only
    # (20 Sep 2026; both tiers went to 'results-cards' with units before).
    for r in resolved:
        key = (r["match"], r["bet_type"], r["pick"])
        if key in _notified:
            continue
        channel_key, msg = result_notification(r)
        log.info("Sending result notification to '%s': %s | %s",
                 channel_key, r["match"], r["result"])
        await asyncio.to_thread(send_to_discord, channel_key, msg)
        _notified.add(key)

    # Picks evaluate_pick() could not settle. Discord-only and deliberately
    # louder than a log line: before 12 Aug 2026 these were silent and a row
    # could age out of the lookback window unsettled. run_auto_results already
    # decides what to announce (first sighting, then again 24h after kickoff)
    # and de-duplicates, so everything here just gets sent.
    for p in stats.get("pending_alerts", []):
        log.warning("PENDING pick needs manual settlement (%s): %s | %s — %s",
                    p["stage"], p["match"], p["pick"], p["reason"])
        await asyncio.to_thread(
            send_to_discord, "results-cards", _format_pending_notification(p)
        )


async def closing_odds_job() -> None:
    try:
        await asyncio.to_thread(run_closing_odds_check)
    except Exception as exc:
        log.error("Closing odds check failed (non-fatal): %s", exc)


async def usage_summary_job() -> None:
    """Daily API usage + cost report to the 'usage' Discord channel."""
    try:
        await asyncio.to_thread(post_usage_summary)
    except Exception as exc:
        log.error("Usage summary failed (non-fatal): %s", exc)


async def tennis_live_results_check() -> None:
    """Tennis mirror of live_results_check — fully independent of the football job."""
    log.info("Running tennis live results check...")
    try:
        stats, resolved = await asyncio.to_thread(run_tennis_auto_results)
    except Exception as exc:
        # Alerted since 5 Nov 2026, same as live_results_check: a feed change
        # that fails every poll must not be a log line only. Deduped per day.
        log.error("Tennis live results check failed: %s", exc)
        try:
            from usage_tracker import alert_job_failure
            await asyncio.to_thread(alert_job_failure, "tennis-results", exc)
        except Exception as inner:
            log.error("Could not raise the tennis results job-failure alert: %s", inner)
        return
    for r in resolved:
        key = (r["match"], r["bet_type"], r["pick"])
        if key in _tennis_notified:
            continue
        # 'Tennis Opus' results only — a late settlement in the legacy history
        # tab is Sheet-only (tennis_result_message decides, 18 Dec 2026)
        msg = tennis_result_message(r)
        if msg is None:
            log.info("Tennis result settled in the '%s' history tab, Sheet only: %s | %s",
                     r.get("tab"), r["match"], r["result"])
            _tennis_notified.add(key)
            continue
        log.info("Sending tennis result notification: %s | %s", r["match"], r["result"])
        # Tennis is Discord-ONLY (no Telegram, own channel — never the
        # football 'results-cards'); send_to_discord never raises
        await asyncio.to_thread(send_to_discord, "tennis-results", msg)
        _tennis_notified.add(key)


async def opus_shadow_results_check() -> None:
    """
    Settle Opus 5 shadow rows. SHEET ONLY — unlike the football and tennis
    result checks above, nothing is delivered anywhere: the shadow is a data
    experiment, so `resolved` is deliberately dropped rather than posted.

    Inert while the 'opus-shadow' channel key is unset (run_opus_auto_results
    returns immediately), so this job costs nothing when the experiment is off.
    """
    try:
        from opus_shadow import run_opus_auto_results
        stats, resolved = await asyncio.to_thread(run_opus_auto_results, 2)
        if stats:
            log.info(
                "Opus shadow settlement: checked=%s updated=%s pending=%s errors=%s",
                stats.get("checked"), stats.get("updated"),
                stats.get("pending"), stats.get("errors"),
            )
            # `resolved` is deliberately dropped — the shadow settles to the
            # sheet only. PENDING rows are NOT dropped: a silently stranded row
            # is how the shadow's data would quietly rot, so they are logged
            # loudly here. They stay out of Discord (no alert channel for the
            # experiment) but are visible in the Railway logs.
            for a in stats.get("pending_alerts") or []:
                log.warning(
                    "Opus shadow PENDING (%s) row %s: %s — %s [%s] score %s — %s",
                    a.get("stage"), a.get("sheet_row"), a.get("match"),
                    a.get("pick"), a.get("bet_type"), a.get("score"), a.get("reason"),
                )
    except Exception as exc:
        # Still non-fatal, but alerted since 5 Nov 2026: on 3 Nov this WARNING
        # was the very first trace of the feed dropping `longName` (13:45 UTC),
        # 20 minutes before production settlement failed. Deduped per day.
        log.warning("Opus shadow results check failed (non-fatal): %s", exc)
        try:
            from usage_tracker import alert_job_failure
            await asyncio.to_thread(alert_job_failure, "opus-shadow-results", exc)
        except Exception as inner:
            log.error("Could not raise the Opus results job-failure alert: %s", inner)


async def referee_backfill_job() -> None:
    """
    Opus shadow ONLY (14 Oct 2026): one small nightly batch of the referee
    cards table — the current season first, then 2025-26 domestic history —
    capped at opus_referees.NIGHTLY_CALL_CAP calls and never taking the
    football RapidAPI plan under 30% of its monthly limit. Spends nothing once
    both windows are scanned, and nothing while the shadow is off.
    """
    try:
        from opus_shadow import OPUS_REFEREE_CARDS, opus_enabled
        if not opus_enabled():
            return
        if not OPUS_REFEREE_CARDS:
            # Off since 1 Dec 2026: match-referee answers "failed" for every match
            # since the 30 Nov feed change (see opus_shadow.OPUS_REFEREE_CARDS).
            log.info("Referee table nightly batch skipped — OPUS_REFEREE_CARDS is off")
            return
        from opus_referees import nightly_backfill
        out = await asyncio.to_thread(nightly_backfill)
        history = out.get("history") or {}
        log.info(
            "Referee table nightly batch: season +%s match(es), history +%s match(es), "
            "%s history day(s) still open, quota left %s%s",
            out["season"].get("matches"), history.get("matches", 0),
            history.get("open_days", "?"), out.get("quota_left"),
            f" — stopped: {out['season'].get('stopped') or history.get('stopped')}"
            if out["season"].get("stopped") or history.get("stopped") else "",
        )
    except Exception as exc:
        log.warning("Referee table nightly batch failed (non-fatal): %s", exc)


def _load_referee_table() -> None:
    """Read the Opus referee tabs once at startup, so a broken tab shows in the
    deploy log rather than first at the 12:00 shadow run. Never fatal."""
    try:
        from opus_shadow import opus_enabled
        if opus_enabled():
            from opus_referees import load
            load()
    except Exception as exc:
        log.warning("Opus referee table did not load at startup (non-fatal): %s", exc)


async def main() -> None:
    init_db()

    scheduler = AsyncIOScheduler()
    scheduler.add_job(
        daily_picks_job, "cron",
        hour=12, minute=0, timezone="Europe/Brussels",
    )
    scheduler.add_job(
        post_weekly_summary, "cron",
        day_of_week="mon", hour=9, minute=5, timezone="Europe/Brussels",
    )
    # ── Interval jobs are PHASE-SHIFTED, not merely spaced ───────────────────
    # Every one of these reads the spreadsheet, and Google's quota is 60 reads
    # per minute per service account across the WHOLE spreadsheet — shared by
    # the football tabs, the tennis tabs, the Opus tab and the usage ledger.
    # Registered back-to-back with no start_date, APScheduler fires all three
    # 30-minute jobs in the SAME pass, and the 15-minute one joins them every
    # other pass, so their reads land in one burst and compete for one minute's
    # budget. The offsets below give each its own minute.
    #
    # This is defence in depth, not the fix for the 20-29 Aug 2026 data loss —
    # that was the picks run reading the full sheet once per pick, and it is
    # fixed at the source in main.daily_picks_job. Interval jobs drift with
    # every Railway restart, so staggering can reduce collisions but can never
    # be relied on to prevent them.
    def _offset(minutes: float):
        return datetime.now(timezone.utc) + timedelta(minutes=minutes)

    scheduler.add_job(
        live_results_check, "interval", minutes=30, start_date=_offset(1),
    )
    scheduler.add_job(
        closing_odds_job, "interval", minutes=15, start_date=_offset(4),
    )
    # Tennis system — independent jobs, never intermixed with the football ones
    scheduler.add_job(
        daily_tennis_picks_job, "cron",
        hour=12, minute=30, timezone="Europe/Brussels",
    )
    # No tennis closing-odds job — Odds API disabled for tennis 6 Aug 2026
    scheduler.add_job(
        tennis_live_results_check, "interval", minutes=30, start_date=_offset(7),
    )
    # Opus 5 shadow settlement — sheet-only, no delivery. Same 30-min cadence as
    # football's but deliberately 9 minutes out of phase with it (1 Sep 2026):
    # the two used to be registered back-to-back with no start_date and fired in
    # the SAME scheduler pass, putting both settlement passes' sheet reads in one
    # minute of the shared 60-read quota.
    #
    # Running them concurrently was never a CORRECTNESS problem and still is not:
    # run_auto_results' shared PENDING-alert state is namespaced per alert_scope,
    # so neither run can consume the other's alert slot no matter which thread
    # gets there first. Keep that namespacing — the phase offset is a quota
    # measure and drifts on every restart, so it cannot be leaned on for safety.
    scheduler.add_job(
        opus_shadow_results_check, "interval", minutes=30, start_date=_offset(10),
    )
    # Usage + cost report — 23:50 so it captures a full day of both pipelines
    scheduler.add_job(
        usage_summary_job, "cron",
        hour=23, minute=50, timezone="Europe/Brussels",
    )
    # Opus referee table backfill — after 23:00 UTC, clear of the 12:00 picks
    # run, the 23:50 Brussels usage report (21:50 UTC) and the evening fixtures.
    scheduler.add_job(
        referee_backfill_job, "cron",
        hour=23, minute=15, timezone="UTC",
    )
    scheduler.start()
    # After start() and on a daemon thread, never awaited before it: gspread
    # sets no request timeout, so a hung Sheets read awaited here would keep
    # the scheduler — Core picks, settlement, every job — from ever starting.
    threading.Thread(target=_load_referee_table, name="referee-table-load", daemon=True).start()

    log.info(
        "Scheduler running — football: daily picks 12:00, "
        "weekly summary Mon 09:05, live results every 30 min, "
        "closing odds every 15 min | tennis: picks 12:30, "
        "live results every 30 min, NO closing odds (Odds API off for "
        "tennis) (Europe/Brussels) | Opus referee batch 23:15 UTC"
    )

    try:
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
