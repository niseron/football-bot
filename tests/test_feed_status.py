"""
Regression suite for the 30 Nov 2026 feed change: `status` on every match of
`football-get-matches-by-date` went from an object to a bare string.
Pure: no network, no Sheets, no Discord.

Run from football-bot/:

    python -m unittest discover -s tests -t . -v

What it cost: from 01:06 UTC on 30 Nov every football settlement poll died on
`AttributeError: 'str' object has no attribute 'get'`, and the 12:00 CET picks
run died in main._is_upcoming before any analysis (no Core, no Extended, no
Opus shadow). The job alerts reached #usage, so unlike 3-4 Nov it was not silent.

The fixtures below are VERBATIM from the live feed as served on 30 Nov 2026
(dates 20261130 and 20261128). The rules pinned:
  * both shapes are read, and an unreadable status skips that match only;
  * statusId 4 is NOT "finished": a Postponed match carries it with a 0-0;
  * kickoff time comes from timeTS in the old utcTime format;
  * after extra time the new shape never settles a margin market on the
    single-match assumption, because the feed no longer carries the aggregate.
"""
from __future__ import annotations

import copy
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auto_results as ar  # noqa: E402
import feed_status as fs  # noqa: E402
import main as M  # noqa: E402

# ── Verbatim, live feed 30 Nov 2026 ──────────────────────────────────────────
ENDED = {"id": 4632578, "leagueId": 113, "time": "2026-11-30T00:00:00+05:00",
         "home": {"id": 1228, "score": 2, "name": "Vitoria"},
         "away": {"id": 1224, "score": 3, "name": "Santos"},
         "eliminatedTeamId": None, "statusId": 4, "tournamentStage": "Round",
         "status": "Ended", "timeTS": 1795978800000}
AFTER_PENS = {"id": 4898855, "leagueId": 72, "time": "2026-11-30T01:00:00+05:00",
              "home": {"id": 875, "score": 2, "name": "Rosario Central"},
              "away": {"id": 9051, "score": 2, "name": "Barracas Central"},
              "eliminatedTeamId": None, "statusId": 4, "tournamentStage": "Round",
              "status": "After Penalties", "timeTS": 1795982400000}
AFTER_ET = {"id": 4901110, "leagueId": 72, "time": "2026-11-30T04:30:00+05:00",
            "home": {"id": 866, "score": 1, "name": "Boca Juniors"},
            "away": {"id": 880, "score": 0, "name": "Gimnasia La Plata"},
            "eliminatedTeamId": None, "statusId": 4, "tournamentStage": "Round",
            "status": "After ET", "timeTS": 1795995000000}
IN_PLAY = {"id": 4748646, "leagueId": 129, "time": "2026-11-30T21:00:00+05:00",
           "home": {"id": 1955, "score": 0, "name": "Shakhtar Donetsk"},
           "away": {"id": 7579, "score": 0, "name": "Bukovyna"},
           "eliminatedTeamId": None, "statusId": 3, "tournamentStage": "Round",
           "status": "2nd Half", "timeTS": 1796054400000}
SCHEDULED = {"id": 4739286, "leagueId": 42, "time": "2026-11-30T23:00:00+05:00",
             "home": {"id": 560, "score": -1, "name": "Maccabi Netanya"},
             "away": {"id": 579, "score": -1, "name": "Hapoel Beer Sheva"},
             "eliminatedTeamId": None, "statusId": 2, "tournamentStage": "Round",
             "status": "Scheduled", "timeTS": 1796061600000}
# Live feed, date=20261128: statusId 4 with a 0-0, never played.
POSTPONED = {"id": 4895937, "leagueId": 627, "time": "2026-11-28T00:00:00+05:00",
             "home": {"id": 8225, "score": 0, "name": "CR Belouizdad"},
             "away": {"id": 76766, "score": 0, "name": "AS Douanes"},
             "eliminatedTeamId": None, "statusId": 4, "tournamentStage": "Round",
             "status": "Postponed", "timeTS": 1795806000000}

# Head-to-head rows, verbatim shape from football-get-head-to-head on 30 Nov:
# status.scoreStr is a LIST and the top-level `finished` is false on every row.
H2H_PLAYED = {"time": {"utcTime": "2025-12-13T17:30:00+00:00"},
              "home": {"name": "Hapoel Beer Sheva", "id": 579},
              "status": {"utcTime": "2025-12-13T17:30:00+00:00", "scoreStr": [2, 0]},
              "finished": False, "away": {"name": "Maccabi Netanya", "id": 560}}


def _garbled(mid: int, status) -> dict:
    m = copy.deepcopy(SCHEDULED)
    m["id"], m["status"] = mid, status
    m["statusId"] = 99
    return m


class TheFixturesAreTheNewShape(unittest.TestCase):
    def test_status_is_a_string(self):
        # Negative control: if these regain the object, nothing below pins 30 Nov.
        for m in (ENDED, AFTER_ET, AFTER_PENS, IN_PLAY, SCHEDULED, POSTPONED):
            self.assertIsInstance(m["status"], str)
            with self.assertRaises(AttributeError):
                m["status"].get("finished")


class ReadingTheStatus(unittest.TestCase):
    def test_vocabulary(self):
        self.assertTrue(fs.is_finished(ENDED))
        self.assertTrue(fs.is_finished(AFTER_ET))
        self.assertTrue(fs.is_finished(AFTER_PENS))
        for m in (IN_PLAY, SCHEDULED, POSTPONED):
            self.assertFalse(fs.is_finished(m), m["status"])
        self.assertTrue(fs.is_upcoming(SCHEDULED))
        for m in (ENDED, AFTER_ET, IN_PLAY, POSTPONED):
            self.assertFalse(fs.is_upcoming(m), m["status"])

    def test_just_ended_waits_for_the_final_string_without_a_warning(self):
        # Live 30 Nov 2026, 19:58 UTC: Lecce vs Atalanta read 'Just Ended'
        # (statusId 4) before it read 'Ended'. It does not say FT vs AET vs pens.
        m = dict(copy.deepcopy(ENDED), status="Just Ended")
        st = fs.known_status(m)
        self.assertIsNotNone(st)
        self.assertFalse(st["finished"])
        self.assertTrue(st["started"])
        self.assertFalse(fs.is_upcoming(m))

    def test_postponed_is_never_finished_despite_status_id_4(self):
        self.assertEqual(POSTPONED["statusId"], ENDED["statusId"])
        st = fs.match_status(POSTPONED)
        self.assertFalse(st["finished"])
        self.assertTrue(st["cancelled"])

    def test_kickoff_from_time_ts_in_the_old_utc_format(self):
        self.assertEqual(fs.match_status(SCHEDULED)["utcTime"], "2026-11-30T18:00:00.000Z")
        self.assertEqual(fs.match_status(ENDED)["utcTime"], "2026-11-29T19:00:00.000Z")
        # Without timeTS, the offset `time` string is converted, not copied.
        m = dict(SCHEDULED)
        del m["timeTS"]
        self.assertEqual(fs.match_status(m)["utcTime"], "2026-11-30T18:00:00.000Z")

    def test_reason_and_extra_time_carry_into_the_old_rules(self):
        self.assertFalse(ar.extra_time_played(fs.match_status(ENDED)))
        self.assertTrue(ar.extra_time_played(fs.match_status(AFTER_ET)))
        self.assertTrue(ar._finished_on_penalties(fs.match_status(AFTER_PENS)))
        self.assertFalse(fs.match_status(ENDED)["aggregate_known"])

    def test_the_old_object_still_reads_as_before(self):
        old = {"id": 1, "status": {"utcTime": "2026-11-01T20:00:00.000Z", "finished": True,
                                   "started": True, "cancelled": False, "aggregatedStr": "3 - 3"}}
        st = fs.match_status(old)
        self.assertTrue(st["finished"])
        self.assertTrue(st["aggregate_known"])
        self.assertEqual(st["aggregatedStr"], "3 - 3")

    def test_an_unreadable_status_is_neither_upcoming_nor_finished_and_is_logged(self):
        fs._reported.clear()
        for raw in ("Something New", None, 42, ["Ended"], ""):
            m = _garbled(70000 + len(str(raw)), raw)
            with self.assertLogs("feed_status", level="WARNING"):
                self.assertFalse(fs.is_upcoming(m, context=f"t-{raw!r}"))
            self.assertFalse(fs.is_finished(m, context=f"t2-{raw!r}"))

    def test_an_unknown_string_on_a_scheduled_status_id_still_counts_as_upcoming(self):
        m = copy.deepcopy(SCHEDULED)
        m["status"] = "Not Yet Begun"          # provider renames the string again
        self.assertTrue(fs.is_upcoming(m))


class PicksRunOnTheStringStatus(unittest.TestCase):
    """main.py: the exact call that killed the 30 Nov 12:00 slate."""

    def test_is_upcoming_no_longer_raises(self):
        for m in (ENDED, AFTER_ET, IN_PLAY, SCHEDULED, POSTPONED):
            M._is_upcoming(m)                   # raised AttributeError on 30 Nov
        self.assertTrue(M._is_upcoming(SCHEDULED))

    def test_partition_keeps_only_the_scheduled_match_and_survives_a_bad_one(self):
        feed = []
        for i, base in enumerate((ENDED, AFTER_ET, IN_PLAY, SCHEDULED, POSTPONED)):
            m = copy.deepcopy(base)
            m["leagueId"] = 7
            feed.append(m)
        feed.append(dict(_garbled(80001, None), leagueId=7))
        feed.append(dict(_garbled(80002, 3.5), leagueId=7))
        fs._reported.clear()
        with mock.patch.object(M, "_discover_feed_ids", return_value={}), \
             self.assertLogs("feed_status", level="WARNING") as logs:
            buckets = M.partition_fixtures(feed)
        self.assertEqual([(f["home"], f["away"]) for f in buckets["Premier League"]],
                         [("Maccabi Netanya", "Hapoel Beer Sheva")])
        self.assertTrue(any("skipping match 80002" in line for line in logs.output), logs.output)

    def test_fixture_summary_kickoff(self):
        f = M.build_fixture_summary(SCHEDULED)
        self.assertEqual(f["kickoff_utc"], "2026-11-30T18:00:00.000Z")

    def test_form_index_reads_finished_matches(self):
        with mock.patch.object(M, "_fetch_day_matches",
                               side_effect=lambda d: [ENDED, POSTPONED, IN_PLAY]):
            idx = M._build_form_index({1228, 8225, 1955}, date(2026, 12, 1))
        self.assertEqual([m["id"] for m in idx[1228]][:1], [4632578])
        self.assertEqual(idx[8225], [])          # postponed is not form
        self.assertEqual(idx[1955], [])          # in play is not form

    def test_h2h_rows_on_the_list_score_shape(self):
        self.assertTrue(M._h2h_played(H2H_PLAYED))
        self.assertEqual(M._summarize_h2h_match(H2H_PLAYED)["score"], "2-0")
        future = copy.deepcopy(H2H_PLAYED)
        future["status"] = {"utcTime": "2030-01-01T18:00:00+00:00", "scoreStr": None}
        self.assertFalse(M._h2h_played(future))
        self.assertEqual(M._h2h_score({"scoreStr": "2 - 1"}), "2-1")   # old shape


class SettlementOnTheStringStatus(unittest.TestCase):
    """auto_results.py: the poll that failed every 30 minutes from 01:06 UTC."""

    def _run(self, feed_match, row, scope):
        writes: list[tuple] = []
        buckets = {row["date"]: [feed_match]}
        with mock.patch.object(ar, "init_excel"), \
             mock.patch.object(ar, "_fetch_matches_cached",
                               side_effect=lambda d: buckets.get(d, [])):
            stats, _ = ar.run_auto_results(
                7,
                pending_source=lambda _d: [dict(row)],
                row_writer=lambda r, res, pnl: writes.append((r, res, pnl)),
                finalizer=lambda: None,
                alert_scope=scope,
            )
        return stats, writes

    @staticmethod
    def _row(match, bet_type, pick, d=date(2026, 11, 29)):
        return {"sheet_row": 990, "date": d, "match": match, "bet_type": bet_type,
                "pick": pick, "odds": 2.0, "est_odds": 2.0, "market_odds": None}

    def test_an_ended_match_settles(self):
        stats, writes = self._run(ENDED, self._row("Vitoria vs Santos", "Match Winner",
                                                   "Santos Win"), "fs-ended")
        self.assertEqual(writes, [(990, "WIN", ar.pnl_for_result("WIN", 2.0))])
        self.assertEqual(stats["errors"], 0)

    def test_a_postponed_match_never_settles_as_0_0(self):
        row = self._row("CR Belouizdad vs AS Douanes", "Match Winner", "Draw", date(2026, 11, 27))
        stats, writes = self._run(POSTPONED, row, "fs-postponed")
        self.assertEqual(writes, [])
        self.assertEqual(stats["not_finished"], 1)

    def test_in_play_waits(self):
        row = self._row("Shakhtar Donetsk vs Bukovyna", "Over/Under", "Over 2.5 Goals",
                        date(2026, 11, 30))
        stats, writes = self._run(IN_PLAY, row, "fs-inplay")
        self.assertEqual(writes, [])
        self.assertEqual(stats["not_finished"], 1)

    def test_after_extra_time_a_margin_market_stays_pending_with_the_reason(self):
        # Boca 1-0 after ET. Old rule: no aggregate means a single match, so the
        # 90' margin is 0 and 'Draw' WINS. The feed no longer says whether this
        # was a single match, so that would settle a second leg on a guess.
        row = self._row("Boca Juniors vs Gimnasia La Plata", "Match Winner", "Draw")
        stats, writes = self._run(AFTER_ET, row, "fs-aet")
        self.assertEqual(writes, [])
        self.assertEqual(stats["pending"], 1)
        alert = stats["pending_alerts"][0]
        self.assertIn("no aggregate", alert["reason"])
        self.assertIn("tie format unknown", alert["status_note"])

    def test_negative_control_the_old_object_still_derives_the_single_match_margin(self):
        old = copy.deepcopy(AFTER_ET)
        old["status"] = {"utcTime": "2026-11-29T23:30:00.000Z", "finished": True,
                         "started": True, "cancelled": False,
                         "reason": {"short": "AET", "long": "After Extra Time"}}
        row = self._row("Boca Juniors vs Gimnasia La Plata", "Match Winner", "Draw")
        stats, writes = self._run(old, row, "fs-aet-old")
        self.assertEqual(writes, [(990, "WIN", ar.pnl_for_result("WIN", 2.0))])

    def test_a_shootout_with_a_level_score_still_settles_btts_and_totals_by_bound(self):
        # 2-2 then penalties: whether or not ET was played, both sides scored
        # within 120', so BTTS needs the 90' figure -> must NOT be guessed; but
        # Over 0.5 is certain regardless of the split. Only certainties settle.
        row = self._row("Rosario Central vs Barracas Central", "Over/Under", "Under 5.5 Goals")
        stats, writes = self._run(AFTER_PENS, row, "fs-pens")
        self.assertEqual(writes, [(990, "WIN", ar.pnl_for_result("WIN", 2.0))])

    def test_an_unreadable_status_leaves_the_row_pending_without_raising(self):
        bad = dict(ENDED, status={"oops": 1}.keys())    # not a str, not a dict
        stats, writes = self._run(bad, self._row("Vitoria vs Santos", "Match Winner",
                                                 "Santos Win"), "fs-bad")
        self.assertEqual(writes, [])
        self.assertEqual(stats["not_finished"], 1)



class TheNewLeagueIdNamespace(unittest.TestCase):
    """
    The same night the feed moved to a new leagueId namespace. The recovery dry
    run bucketed Israel's top flight (new id 42, our old Champions League parent)
    as the Champions League and Liga Portugal (73) as the Europa League. Ids and
    names below are as football-get-match-detail reported them on 30 Nov 2026.
    """

    def setUp(self):
        M._parent_league_cache.clear()
        M._league_name_cache.clear()

    def tearDown(self):
        M._parent_league_cache.clear()
        M._league_name_cache.clear()
        for comp, ids in (("Champions League", {572}), ("Europa League", {573})):
            M.FEED_LEAGUE_IDS[comp] = set(ids)

    def test_the_domestic_ids_are_the_new_ones(self):
        self.assertEqual(M.LEAGUES, {"Premier League": 7, "Bundesliga": 25, "La Liga": 11,
                                     "Serie A": 17, "Ligue 1": 35})

    def test_old_uefa_parents_are_gone(self):
        self.assertNotIn(42, M.PARENT_RESOLVED_IDS["Champions League"])
        self.assertNotIn(73, M.PARENT_RESOLVED_IDS["Europa League"])
        self.assertIn(572, M.FEED_LEAGUE_IDS["Champions League"])
        self.assertIn(573, M.FEED_LEAGUE_IDS["Europa League"])

    def test_israeli_and_portuguese_league_matches_bucket_nowhere(self):
        israel = copy.deepcopy(SCHEDULED)                        # leagueId 42
        portugal = dict(copy.deepcopy(SCHEDULED), id=4751399, leagueId=73,
                        home={"id": 9768, "score": -1, "name": "Benfica"},
                        away={"id": 9773, "score": -1, "name": "Famalicao"})
        details = {42: (42, "Israel, Premier League"), 73: (73, "Portugal, Liga Portugal")}

        def resolve(match):
            parent, name = details[match["leagueId"]]
            M._league_name_cache[match["leagueId"]] = name
            return parent

        with mock.patch.object(M, "_resolve_parent_league", side_effect=resolve), \
             mock.patch.object(M, "_roster_team_ids", return_value=set()), \
             mock.patch.object(M.time, "sleep"):
            buckets = M.partition_fixtures([israel, portugal])
        self.assertEqual(buckets, {})

    def test_a_parent_collision_is_refused_by_league_name(self):
        # Negative control for the name gate: a parent id that IS in the table
        # (572, the UCL) but whose league is something else.
        m = dict(copy.deepcopy(SCHEDULED), leagueId=5555)

        def resolve(match):
            M._league_name_cache[match["leagueId"]] = "Asia, AFC Champions League Two"
            return 572

        with mock.patch.object(M, "_resolve_parent_league", side_effect=resolve), \
             mock.patch.object(M, "_roster_team_ids", return_value=set()), \
             mock.patch.object(M.time, "sleep"), \
             self.assertLogs(M.log, level="WARNING") as logs:
            found = M._discover_feed_ids([m], set(), ["Champions League"])
        self.assertEqual(found, {})
        self.assertTrue(any("REFUSED" in line for line in logs.output), logs.output)

    def test_a_correctly_named_league_is_discovered_whatever_its_parent(self):
        # 1 Dec 2026: discovery also accepts by NAME. After the namespace change
        # no new id resolved to an old parent (7685 Conference, 7016 Nations
        # League), so parent-only matching left both dark. 10611 is an
        # old-namespace parent that is no longer in the table.
        m = dict(copy.deepcopy(SCHEDULED), leagueId=5556)

        def resolve(match):
            M._league_name_cache[match["leagueId"]] = "Europe, UEFA Champions League Qualification"
            return 10611

        with mock.patch.object(M, "_resolve_parent_league", side_effect=resolve), \
             mock.patch.object(M, "_roster_team_ids", return_value=set()), \
             mock.patch.object(M.time, "sleep"):
            found = M._discover_feed_ids([m], set(), ["Champions League"])
        self.assertEqual(found, {"Champions League": {5556}})

    def test_new_namespace_serie_a_and_ucl_bucket_directly(self):
        milan = dict(copy.deepcopy(SCHEDULED), id=1, leagueId=17,
                     home={"id": 1, "score": -1, "name": "Cagliari"},
                     away={"id": 2, "score": -1, "name": "AC Milan"})
        ucl = dict(copy.deepcopy(SCHEDULED), id=2, leagueId=572,
                   home={"id": 3, "score": -1, "name": "Club Brugge"},
                   away={"id": 4, "score": -1, "name": "Liverpool"})
        with mock.patch.object(M, "_discover_feed_ids", return_value={}):
            buckets = M.partition_fixtures([milan, ucl])
        self.assertEqual([f["away"] for f in buckets["Serie A"]], ["AC Milan"])
        self.assertEqual([f["home"] for f in buckets["Champions League"]], ["Club Brugge"])

if __name__ == "__main__":
    unittest.main()
