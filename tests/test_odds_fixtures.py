"""
Regression suite for 1 Dec 2026, the second day of the provider change. Pure:
no network, no Sheets, no Discord, no sleeping.

Run from football-bot/:

    python -m unittest discover -s tests -t . -v

What was found, measured against ESPN's per-league schedules:
  * The Conference League (new id 7685) and the Nations League (new id 7016,
    one id for every tier and group) were dark. Discovery matched parents only,
    and no new id resolves to an old parent (10216/10615, 9806-9809).
  * The by-date feed returns a fixed ~50-match subset of each date. It held
    102 of 102 big-five/UEFA matches of 24-30 Nov but 0 of 9 Belgian Pro League
    ones, and no Belgian league match on any date 12 Nov-11 Dec. It has no
    per-league route, so Jupiler fixtures come from The Odds API
    (odds_fixtures.py) and settle from its final scores.
  * The stats endpoint answers in a flat competitorId shape (it agreed with
    ESPN on 48 of 48 figures). The lineup payload is a list, which crashed the
    second-yellow read. match-referee answers "failed" for every match.
  * Opus may pick no stats market blind: cards are off, and corners / shots
    on target need a real average on both sides.

Each rule below is pinned together with its negative control.
"""
from __future__ import annotations

import asyncio
import copy
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auto_results as ar  # noqa: E402
import main as M  # noqa: E402
import odds_fixtures as OF  # noqa: E402
import opus_shadow as OS  # noqa: E402
import run_all  # noqa: E402

UTC = timezone.utc


def _feed(mid, lid, home, away, ko, *, status="Scheduled", hs=-1, as_=-1, hid=None, aid=None):
    """One match in the by-date feed's 30 Nov 2026 shape."""
    return {"id": mid, "leagueId": lid, "time": ko.strftime("%Y-%m-%dT%H:%M:%S+00:00"),
            "timeTS": int(ko.timestamp() * 1000),
            "home": {"id": hid or mid * 10, "score": hs, "name": home},
            "away": {"id": aid or mid * 10 + 1, "score": as_, "name": away},
            "eliminatedTeamId": None, "statusId": 2 if status == "Scheduled" else 4,
            "status": status}


# /v4/sports/soccer_epl/scores?daysFrom=3, verbatim, 1 Dec 2026. The feed had
# the same 0-4 for this match.
SCORES_EVENT = {"id": "ab87184803a63f7b679f1d12b01c3271", "sport_key": "soccer_epl",
                "commence_time": "2026-11-28T15:00:00Z", "completed": True,
                "home_team": "Manchester United", "away_team": "Brentford",
                "scores": [{"name": "Manchester United", "score": "0"},
                           {"name": "Brentford", "score": "4"}],
                "last_update": "2026-11-29T00:01:39Z"}
SCORES_UPCOMING = {"id": "c7aff6bfea3ca1c4b177694977831b85", "sport_key": "soccer_epl",
                   "commence_time": "2026-12-01T20:00:00Z", "completed": False,
                   "home_team": "Coventry City", "away_team": "Ipswich Town",
                   "scores": None, "last_update": None}

# football-get-match-event-all-stats, Nottingham Forest (29) v Chelsea (106),
# 27 Nov 2026: the four settlement items plus two others, verbatim fields.
FLAT_STATS = {"status": "success", "response": {"stats": [
    {"id": 10, "name": "Possession", "competitorId": 29, "value": "35%"},
    {"id": 10, "name": "Possession", "competitorId": 106, "value": "65%"},
    {"id": 8, "name": "Corners", "competitorId": 29, "value": "1"},
    {"id": 8, "name": "Corners", "competitorId": 106, "value": "2"},
    {"id": 1, "name": "Yellow Cards", "competitorId": 29, "categoryName": "Discipline", "value": "2"},
    {"id": 1, "name": "Yellow Cards", "competitorId": 106, "categoryName": "Discipline", "value": "3"},
    {"id": 2, "name": "Red Cards", "competitorId": 29, "categoryName": "Discipline", "value": "0"},
    {"id": 2, "name": "Red Cards", "competitorId": 106, "categoryName": "Discipline", "value": "0"},
    {"id": 4, "name": "Shots On Target", "competitorId": 29, "categoryName": "Shots", "value": "7"},
    {"id": 4, "name": "Shots On Target", "competitorId": 106, "categoryName": "Shots", "value": "3"},
    {"id": 3, "name": "Total Shots", "competitorId": 29, "categoryName": "Shots", "value": "10"},
]}}


class TheDarkCompetitions(unittest.TestCase):
    """The new ids bucket directly, and discovery finds a competition by NAME."""

    def setUp(self):
        M._parent_league_cache.clear()
        M._league_name_cache.clear()
        for p in (mock.patch.object(M, "_roster_team_ids", return_value=set()),
                  mock.patch.object(M.time, "sleep")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(M._parent_league_cache.clear)
        self.addCleanup(M._league_name_cache.clear)

    def test_conference_and_nations_league_bucket_directly(self):
        ko = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
        feed = [_feed(4828857, 7685, "FC Thun", "KAA Gent", ko),
                _feed(4672308, 7016, "Turkiye", "Belgium", ko)]
        with mock.patch.object(M, "_discover_feed_ids", return_value={}) as disc:
            buckets = M.partition_fixtures(feed)
        self.assertEqual([f["home"] for f in buckets["Conference League"]], ["FC Thun"])
        self.assertEqual([f["home"] for f in buckets["Nations League"]], ["Turkiye"])
        # Seeded, so no lookup is needed for either.
        self.assertNotIn("Conference League", disc.call_args[0][2])

    def test_no_old_namespace_number_survives(self):
        # In the new namespace an old number names another league (42 = Israel).
        stale = {937988, 937351, 40, 42, 73, 10216, 10615, 10611, 10613,
                 9806, 9807, 9808, 9809, *range(920741, 920755)}
        for comp, ids in M.FEED_LEAGUE_IDS.items():
            self.assertFalse(ids & stale, comp)
        for comp, ids in M.PARENT_RESOLVED_IDS.items():
            self.assertFalse(ids & stale, comp)
        self.assertEqual(M.FEED_LEAGUE_IDS["Jupiler Pro League"], set())

    def _discover(self, name, parent, missing):
        m = _feed(1, 9999, "A", "B", datetime(2026, 12, 11, 19, 45, tzinfo=UTC))

        def resolve(match):
            M._league_name_cache[match["leagueId"]] = name
            return parent
        with mock.patch.object(M, "_resolve_parent_league", side_effect=resolve):
            return M._discover_feed_ids([m], set(), missing)

    def test_conference_league_is_found_by_name_whatever_its_parent(self):
        self.assertEqual(self._discover("Europe, UEFA Conference League", 8888, ["Conference League"]),
                         {"Conference League": {9999}})

    def test_negative_control_without_the_name_a_foreign_parent_finds_nothing(self):
        self.assertEqual(self._discover("", 8888, ["Conference League"]), {})

    def test_jupiler_is_found_by_name_should_the_feed_carry_it_again(self):
        self.assertEqual(self._discover("Belgium, Pro League", 9999, ["Jupiler Pro League"]),
                         {"Jupiler Pro League": {9999}})

    def test_the_belgian_second_tier_and_cup_are_never_jupiler(self):
        for name in ("Belgium, First Division B", "Belgium, Belgian Cup",
                     "Belgium, Pro League Women", "Belgium, Super Cup"):
            self.assertEqual(self._discover(name, 9999, ["Jupiler Pro League"]), {}, name)

    def test_womens_and_youth_uefa_competitions_are_refused(self):
        for name, comp in (("Europe, UEFA Women's Nations League A", "Nations League"),
                           ("Europe, UEFA Youth League", "Champions League"),
                           ("Asia, AFC Champions League Elite", "Champions League")):
            self.assertEqual(self._discover(name, 7777, [comp]), {}, name)


class OddsApiFixtures(unittest.TestCase):
    """Jupiler's fixtures come from the free /events list, never doubling a feed fixture."""

    AFTER = datetime(2026, 12, 11, 11, 0, tzinfo=UTC)
    UNTIL = datetime(2026, 12, 12, 19, 0, tzinfo=UTC)
    EVENTS = [
        {"id": "e1", "commence_time": "2026-12-11T19:45:00Z",
         "home_team": "KRC Genk", "away_team": "Oud-Heverlee Leuven"},
        {"id": "e2", "commence_time": "2026-12-12T19:45:00Z",          # after the feed horizon
         "home_team": "Zulte Waregem", "away_team": "Standard Liege"},
        {"id": "e3", "commence_time": "2026-12-11T09:00:00Z",          # already started
         "home_team": "A", "away_team": "B"},
    ]

    def test_events_become_fixture_summaries_inside_the_window(self):
        out = OF.fixtures_from_events(self.EVENTS, self.AFTER, self.UNTIL)
        self.assertEqual(out, [{"match_id": None, "home": "KRC Genk", "away": "Oud-Heverlee Leuven",
                                "kickoff_utc": "2026-12-11T19:45:00.000Z", "home_id": None,
                                "away_id": None, "fixture_source": "odds-api"}])

    def test_the_pool_fills_only_a_competition_the_feed_carries_none_of(self):
        ko = datetime(2026, 12, 12, 15, 0, tzinfo=UTC)
        feed = [_feed(1, 7, "Arsenal", "Chelsea", ko)]
        jup = OF.fixtures_from_events(self.EVENTS[:1], self.AFTER, self.UNTIL)
        calls = []

        def upcoming(comp, after, until):
            calls.append((comp, until))
            return jup if comp == "Jupiler Pro League" else []
        with mock.patch.object(M, "_discover_feed_ids", return_value={}), \
                mock.patch.object(OF, "upcoming_fixtures", side_effect=upcoming):
            pool = M.fixture_pool(feed)
        self.assertEqual(pool["Jupiler Pro League"], jup)
        self.assertEqual([f["home"] for f in pool["Premier League"]], ["Arsenal"])
        self.assertNotIn("fixture_source", pool["Premier League"][0])
        self.assertNotIn("Premier League", [c for c, _ in calls])   # the feed had it
        # The window ends where the feed's own buckets end.
        self.assertTrue(all(until == ko for _c, until in calls))

    def test_only_league_competitions_and_matching_sport_keys(self):
        # A cup or UEFA knockout has extra time the /scores endpoint cannot show.
        self.assertEqual(set(OF.FALLBACK_COMPETITIONS), {"Jupiler Pro League", *M.LEAGUES})
        for comp, key in OF.FALLBACK_SPORT_KEYS.items():
            self.assertEqual(M.ODDS_API_SPORT_KEYS[comp], key, comp)


class OddsApiResults(unittest.TestCase):
    """A row the feed cannot see settles from The Odds API's final score."""

    ROW = {"sheet_row": 950, "date": date(2026, 11, 28), "match": "Manchester United vs Brentford",
           "bet_type": "Match Winner", "pick": "Brentford Win", "odds": 2.9, "est_odds": 2.9,
           "market_odds": 2.9, "league": "Premier League", "kickoff_utc": "2026-11-28T15:00:00.000Z"}

    def _run(self, row, scores, *, due=True, **kw):
        writes = []
        with mock.patch.object(ar, "init_excel"), \
                mock.patch.object(ar, "_fetch_matches_cached", return_value=[]), \
                mock.patch.object(OF, "scores_due", return_value=due), \
                mock.patch.object(OF, "score_matches", return_value=scores) as sm, \
                mock.patch.object(ar, "fetch_match_stats") as fs:
            stats, _ = ar.run_auto_results(
                7, pending_source=lambda _d: [dict(row)],
                row_writer=lambda r, res, pnl: writes.append((r, res, pnl)),
                finalizer=lambda: None, alert_scope=f"test-odds-{id(row)}-{due}", **kw)
        return stats, writes, sm, fs

    def test_the_verbatim_scores_event_reads_as_a_finished_feed_match(self):
        m = OF.as_feed_match(SCORES_EVENT)
        self.assertEqual((m["status"], m["home"]["score"], m["away"]["score"]), ("Ended", 0, 4))
        self.assertLess(m["id"], 0)                         # never a feed id
        self.assertTrue(ar.feed_status.is_finished(m))

    def test_not_completed_is_never_finished(self):
        before = OF.as_feed_match(SCORES_UPCOMING, now=datetime(2026, 12, 1, 12, tzinfo=UTC))
        during = OF.as_feed_match(SCORES_UPCOMING, now=datetime(2026, 12, 1, 21, tzinfo=UTC))
        no_score = OF.as_feed_match(dict(SCORES_EVENT, scores=None))
        self.assertEqual((before["status"], during["status"], no_score["status"]),
                         ("Scheduled", "Live", "Live"))
        for m in (before, during, no_score):
            self.assertFalse(ar.feed_status.is_finished(m))

    def test_scores_are_only_bought_once_a_result_can_exist(self):
        ko = "2026-12-11T19:45:00.000Z"
        t0 = datetime(2026, 12, 11, 19, 45, tzinfo=UTC)
        self.assertFalse(OF.scores_due(ko, date(2026, 12, 11), now=t0 + timedelta(minutes=100)))
        self.assertTrue(OF.scores_due(ko, date(2026, 12, 11), now=t0 + timedelta(minutes=120)))
        self.assertFalse(OF.scores_due(ko, date(2026, 12, 11), now=t0 + timedelta(days=4)))
        # No logged kickoff: from the next day only.
        self.assertFalse(OF.scores_due("", date(2026, 12, 11), now=t0 + timedelta(hours=2)))
        self.assertTrue(OF.scores_due("", date(2026, 12, 11), now=t0 + timedelta(hours=6)))

    def test_a_row_missing_from_the_feed_settles_from_the_odds_api(self):
        stats, writes, sm, _ = self._run(self.ROW, [OF.as_feed_match(SCORES_EVENT)])
        self.assertEqual(writes, [(950, "WIN", ar.pnl_for_result("WIN", 2.9))])
        sm.assert_called_once_with("Premier League")

    def test_a_live_odds_api_result_waits(self):
        live = dict(SCORES_EVENT, completed=False)
        stats, writes, _, _ = self._run(self.ROW, [OF.as_feed_match(live)])
        self.assertEqual(writes, [])
        self.assertEqual(stats["not_finished"], 1)

    def test_a_uefa_row_never_reaches_the_odds_api(self):
        row = dict(self.ROW, league="Champions League")
        stats, writes, sm, _ = self._run(row, [OF.as_feed_match(SCORES_EVENT)])
        sm.assert_not_called()
        self.assertEqual((writes, stats["no_match"]), ([], 1))

    def test_nothing_is_bought_before_it_is_due(self):
        stats, writes, sm, _ = self._run(self.ROW, [OF.as_feed_match(SCORES_EVENT)], due=False)
        sm.assert_not_called()
        self.assertEqual(stats["no_match"], 1)

    def test_a_stats_pick_on_an_odds_api_result_stays_pending_without_a_stats_call(self):
        row = dict(self.ROW, bet_type="Total Corners", pick="Over 9.5 Corners")
        stats, writes, _, fs = self._run(row, [OF.as_feed_match(SCORES_EVENT)],
                                         extended_markets=True)
        fs.assert_not_called()
        self.assertEqual((writes, stats["pending"]), ([], 1))

    def test_both_pending_readers_carry_league_and_kickoff(self):
        import excel_tracker as et
        import opus_tracker as ot
        for headers, patch_target, reader in (
                (et.PICKS_HEADERS, (et, "_picks_ws"), et.get_pending_picks_rows),
                (ot.OPUS_HEADERS, (ot, "_opus_ws"), ot.get_pending_opus_rows)):
            row = [""] * len(headers)
            idx = {h: i for i, h in enumerate(headers)}
            row[idx["Date"]] = date.today().strftime("%d-%b-%Y")
            row[idx["Match"]] = "KRC Genk vs Oud-Heverlee Leuven"
            row[idx["Odds"]] = "1.8"
            row[idx["League"]] = "Jupiler Pro League"
            row[idx["Kickoff UTC"]] = "2026-12-11T19:45:00.000Z"
            ws = mock.Mock()
            ws.get_all_values.return_value = [list(headers), row]
            with mock.patch.object(patch_target[0], patch_target[1], return_value=ws):
                got = reader(7)
            self.assertEqual((got[0]["league"], got[0]["kickoff_utc"]),
                             ("Jupiler Pro League", "2026-12-11T19:45:00.000Z"), reader.__name__)


class FlatStatsPayload(unittest.TestCase):
    """The new stats shape is read by team id, or not at all."""

    def test_the_four_settlement_keys_by_team_id(self):
        self.assertEqual(ar._parse_stats(FLAT_STATS, 29, 106),
                         {"corners": [1, 2], "yellow_cards": [2, 3], "red_cards": [0, 0],
                          "ShotsOnTarget": [7, 3]})

    def test_sides_follow_the_ids_not_the_order(self):
        self.assertEqual(ar._parse_stats(FLAT_STATS, 106, 29)["corners"], [2, 1])

    def test_without_team_ids_nothing_is_guessed(self):
        with self.assertLogs(ar.log, level="WARNING"):
            self.assertEqual(ar._parse_stats(FLAT_STATS), {})

    def test_a_stat_one_side_lacks_is_left_out(self):
        partial = copy.deepcopy(FLAT_STATS)
        partial["response"]["stats"] = [s for s in partial["response"]["stats"]
                                         if not (s["name"] == "Corners" and s["competitorId"] == 106)]
        out = ar._parse_stats(partial, 29, 106)
        self.assertNotIn("corners", out)
        self.assertEqual(out["ShotsOnTarget"], [7, 3])

    def test_the_old_grouped_shape_still_parses(self):
        old = {"response": {"stats": [{"stats": [{"key": "corners", "stats": [5, 4]}]}]}}
        self.assertEqual(ar._parse_stats(old), {"corners": [5, 4]})

    def test_a_list_lineup_means_unknown_second_yellows_not_a_crash(self):
        reds = copy.deepcopy(FLAT_STATS)
        for s in reds["response"]["stats"]:
            if s["name"] == "Red Cards" and s["competitorId"] == 106:
                s["value"] = "1"
        lineup = {"status": "success", "response": {"lineup": [{"LineupInsightType": "x"}]}}
        with mock.patch.object(ar, "_rapid_get",
                               side_effect=lambda ep, _p: reds if "all-stats" in ep else lineup):
            out = ar.fetch_match_stats(1, halves=False, dismissals=True, home_id=29, away_id=106)
        self.assertEqual(out["full"]["red_cards"], [0, 1])
        self.assertIsNone(out["second_yellows"])


class OpusNeverPicksAStatsMarketBlind(unittest.TestCase):
    AVG = {"matches_averaged": 9}

    def _run(self, stat_context, picks, fixture_extra=None):
        text = SimpleNamespace(type="text", text=json.dumps({"picks": picks}))
        msg = SimpleNamespace(content=[text], stop_reason="end_turn",
                              usage=SimpleNamespace(input_tokens=1, output_tokens=1))
        fx = {"Premier League": [{"match_id": 5, "home": "Arsenal", "away": "Leeds United",
                                  "home_id": 1, "away_id": 2, **(fixture_extra or {})}]}
        with mock.patch.object(M.claude.messages, "create", return_value=msg) as c, \
                mock.patch("usage_tracker.record_anthropic_usage"):
            out = OS.analyse_with_opus(fx, stat_context)
        return [p["pick"] for p in out], c.call_args.kwargs

    @staticmethod
    def _pick(bet_type, pick, match="Arsenal vs Leeds United"):
        return {"match": match, "league": "Premier League", "bet_type": bet_type,
                "pick": pick, "odds": 1.8}

    def _ctx(self, home=None, away=None):
        return {5: {"home_stats_last10": home if home is not None else self.AVG,
                    "away_stats_last10": away if away is not None else self.AVG}}

    def test_cards_are_off_even_with_full_averages(self):
        kept, _ = self._run(self._ctx(), [self._pick("Total Cards", "Over 3.5 Cards"),
                                          self._pick("Draw No Bet", "Arsenal")])
        self.assertEqual(kept, ["Arsenal"])

    def test_corners_and_shots_on_target_need_both_averages(self):
        picks = [self._pick("Total Corners", "Over 9.5 Corners"),
                 self._pick("Total Shots on Target", "Over 8.5 Shots on Target")]
        kept, _ = self._run(self._ctx(), picks)
        self.assertEqual(kept, ["Over 9.5 Corners", "Over 8.5 Shots on Target"])
        kept, _ = self._run(self._ctx(away="INSUFFICIENT DATA: only 3"), picks)
        self.assertEqual(kept, [])
        kept, _ = self._run(None, picks)                    # no averages at all
        self.assertEqual(kept, [])

    def test_a_stats_pick_on_a_fixture_not_in_the_pool_is_dropped(self):
        kept, _ = self._run(self._ctx(), [self._pick("Total Corners", "Over 9.5 Corners",
                                                     match="Chelsea vs Fulham")])
        self.assertEqual(kept, [])

    def test_goals_markets_are_untouched(self):
        kept, _ = self._run(None, [self._pick("Over/Under 2.5 Goals", "Over 2.5 Goals"),
                                   self._pick("Match Winner", "Arsenal Win")])
        self.assertEqual(kept, ["Over 2.5 Goals", "Arsenal Win"])

    def test_the_prompt_forbids_cards_and_carries_no_referee_section(self):
        _, kw = self._run(self._ctx(), [])
        self.assertNotIn("Total Cards", kw["system"])
        self.assertIn("Never recommend cards markets", kw["system"])
        self.assertNotIn("REFEREE:", kw["system"])
        self.assertFalse(OS.OPUS_REFEREE_CARDS)

    def test_fixture_source_never_reaches_the_payload(self):
        _, kw = self._run(self._ctx(), [], fixture_extra={"fixture_source": "odds-api"})
        self.assertNotIn("fixture_source", kw["messages"][0]["content"])


class RefereeBatchPaused(unittest.TestCase):
    def test_the_nightly_batch_spends_nothing_while_referees_are_off(self):
        with mock.patch("opus_shadow.opus_enabled", return_value=True), \
                mock.patch("opus_referees.nightly_backfill") as nb:
            asyncio.run(run_all.referee_backfill_job())
        nb.assert_not_called()


if __name__ == "__main__":
    unittest.main()
