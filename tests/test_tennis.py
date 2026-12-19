"""
Tennis pipeline regression tests. Pure: no network, no Sheets, no Discord.

Run from football-bot/:
    python -m unittest discover -s tests -t . -v
"""
import unittest

from tennis_excel_tracker import TENNIS_HEADERS, settlement_odds, settlement_pnl


class SettlementPrice(unittest.TestCase):
    """17 Nov 2026: a tennis pick settles at the market price whenever one was
    captured, never at the model's estimate (row 'Joao Fonseca vs Casper Ruud',
    6 Aug 2026, was paid at the 2.10 estimate against a 1.69 market)."""

    def test_market_odds_column_wins(self):
        self.assertEqual(settlement_odds("2.10", "1.69", "59.2"), (1.69, "market"))

    def test_market_prob_rebuilds_the_price_for_older_rows(self):
        price, basis = settlement_odds("2.10", "", "59.2")
        self.assertAlmostEqual(price, 100 / 59.2)
        self.assertTrue(basis.startswith("market"))

    def test_estimate_only_without_any_market_price(self):
        self.assertEqual(settlement_odds("1.75", "", ""), (1.75, "estimate"))

    def test_garbage_market_cells_fall_back_to_the_estimate(self):
        self.assertEqual(settlement_odds("1.75", "n/a", "abc"), (1.75, "estimate"))
        self.assertEqual(settlement_odds("1.75", "0.9", "0"), (1.75, "estimate"))

    def test_pnl_at_the_settlement_price(self):
        price, _ = settlement_odds("2.10", "", "59.2")
        self.assertEqual(settlement_pnl("WIN", price), 0.69)
        self.assertEqual(settlement_pnl("LOSS", price), -1.0)
        self.assertEqual(settlement_pnl("VOID", price), 0.0)

    def test_new_columns_only_ever_append(self):
        # Result/P&L are written to G/H by letter — nothing may move them
        self.assertEqual(TENNIS_HEADERS.index("Result"), 6)
        self.assertEqual(TENNIS_HEADERS.index("P&L"), 7)
        self.assertGreater(TENNIS_HEADERS.index("Market Odds"),
                           TENNIS_HEADERS.index("Player IDs"))


def _summary(p1, p2, r1, r2, i1, i2, start="2026-08-05T21:05:00.000Z"):
    """A fixture summary in build_tennis_fixture_summary's shape."""
    return {"player1": p1, "player2": p2, "player1_rank": r1, "player2_rank": r2,
            "player1_id": i1, "player2_id": i2, "start_utc": start}


class PickFixtureRouting(unittest.TestCase):
    """17 Nov 2026: 88 of 562 picks named their match differently from the feed
    — almost always the pair reversed — so the exact-string lookup missed and
    they got no ranks, no player ids and no start time, and went to
    'tennis-picks-lower' whatever the ranks. Real misrouted rows below."""

    def setUp(self):
        from tennis_main import TENNIS_LOWER_TIER_LABEL, TENNIS_TOP_TIER_LABEL
        self.TOP, self.LOW = TENNIS_TOP_TIER_LABEL, TENNIS_LOWER_TIER_LABEL
        # Pool order as the feed lists it; the model wrote each pair reversed
        self.pool = {
            "ATP": [
                _summary("Thiago Agustin Tirante", "Taylor Fritz", 98, 4, 70001, 24008),
                _summary("Casper Ruud", "Joao Fonseca", 12, 30, 30001, 30002),
                _summary("Bryce Nakashima", "Quinn Vandecasteele", 260, 410, 40001, 40002),
                _summary("Arthur Rinderknech", "Brandon Nakashima", 25, 33, 40003, 40004),
            ],
            "WTA": [_summary("Ann Li", "Elena Rybakina", 60, 5, 50001, 50002,
                             start="2026-08-07T23:00:00.000Z")],
        }

    def _attach(self, match):
        from tennis_main import attach_fixture_context
        pick = {"match": match, "bet_type": "Match Winner", "pick": "x Win"}
        ok = attach_fixture_context(pick, self.pool)
        return ok, pick

    def test_fritz_reversed_gets_ranks_ids_start_and_top_tier(self):
        ok, p = self._attach("Taylor Fritz vs Thiago Agustin Tirante")
        self.assertTrue(ok)
        self.assertEqual(p["match"], "Thiago Agustin Tirante vs Taylor Fritz")
        self.assertEqual(p["ranks"], "#98 vs #4")
        self.assertEqual(p["rank_tier"], self.TOP)
        self.assertEqual(p["player_ids"], "atp:70001|24008")
        self.assertEqual(p["start_utc"], "2026-08-05T21:05:00.000Z")

    def test_fonseca_vs_ruud_reversed(self):
        ok, p = self._attach("Joao Fonseca vs Casper Ruud")
        self.assertTrue(ok)
        self.assertEqual(p["player_ids"], "atp:30001|30002")
        self.assertEqual(p["rank_tier"], self.TOP)

    def test_rybakina_reversed_resolves_on_the_wta_list(self):
        ok, p = self._attach("Elena Rybakina vs Ann Li")
        self.assertTrue(ok)
        self.assertEqual(p["player_ids"], "wta:50001|50002")
        self.assertEqual(p["rank_tier"], self.TOP)

    def test_accents_and_case_still_resolve(self):
        ok, p = self._attach("joão fonseca vs CASPER RUUD")
        self.assertTrue(ok)
        self.assertEqual(p["match"], "Casper Ruud vs Joao Fonseca")

    def test_exact_name_beats_a_namesake(self):
        # Brandon and Bryce Nakashima are both fuzzy matches for each other;
        # the opponent and the exact name must decide, never list order
        ok, p = self._attach("Brandon Nakashima vs Arthur Rinderknech")
        self.assertTrue(ok)
        self.assertEqual(p["player_ids"], "atp:40003|40004")

    def test_unknown_match_stays_lower_tier_without_ids(self):
        ok, p = self._attach("Novak Djokovic vs Rafael Nadal")
        self.assertFalse(ok)
        self.assertEqual(p["rank_tier"], self.LOW)
        self.assertEqual(p["player_ids"], "")

    def test_negative_control_the_old_exact_lookup_misses_the_reversal(self):
        exact = {f"{f['player1']} vs {f['player2']}" for fs in self.pool.values() for f in fs}
        self.assertNotIn("Taylor Fritz vs Thiago Agustin Tirante", exact)

    def test_ambiguity_is_refused(self):
        from tennis_main import best_fixture_match
        cands = [("A. Smith", "Jan Novak", 1), ("B. Smith", "Jan Novak", 2)]
        self.assertIsNone(best_fixture_match("Smith", "Jan Novak", cands))

    def test_settlement_fallback_uses_the_same_matcher(self):
        from tennis_auto_results import _find_fixture
        slate = [
            {"player1": {"name": "Bryce Nakashima"}, "player2": {"name": "Arthur Rinderknech"}, "id": 1},
            {"player1": {"name": "Arthur Rinderknech"}, "player2": {"name": "Brandon Nakashima"}, "id": 2},
        ]
        self.assertEqual(_find_fixture(slate, "Brandon Nakashima", "Arthur Rinderknech")["id"], 2)


def _row(bet, conf, result, pnl, bank=""):
    from tennis_excel_tracker import TENNIS_HEADERS
    r = [""] * len(TENNIS_HEADERS)
    r[0], r[1], r[2], r[3], r[4] = "10-Oct-2026", "A vs B", bet, "A Win", "1.80"
    r[5], r[6], r[7] = conf, result, str(pnl)
    r[TENNIS_HEADERS.index("Bankroll € (SIM)")] = bank
    return r


class TennisSummaryLabels(unittest.TestCase):
    """17 Nov 2026: 'ROI' showed the SIM bankroll drawdown (-55.3%) while the
    per-bet ROI was -5.6%, and 'best bet type' / 'best confidence' crowned
    12-pick groups because they lost least."""

    def _cells(self, rows):
        from tennis_excel_tracker import _tennis_summary_data
        return {str(r[0]).strip(): r[1] for r in _tennis_summary_data(rows) if r and len(r) > 1}

    def test_bankroll_change_is_not_called_roi(self):
        rows = [_row("Match Winner", "High", "LOSS", -1, bank="90")] * 10
        cells = self._cells(rows)
        self.assertNotIn("ROI", cells)
        self.assertEqual(cells["Bankroll change"], "-10.0%")
        self.assertEqual(cells["ROI per unit staked"], "-100.0%")

    def test_best_group_needs_twenty_settled_picks(self):
        rows = ([_row("Match Winner", "Medium", "LOSS", -1)] * 25
                + [_row("Total Games", "Low", "WIN", 0.9)] * 12)
        cells = self._cells(rows)
        self.assertEqual(cells["Best bet type (20+ settled)"], "Match Winner (25 settled)")
        self.assertEqual(cells["Best confidence level (20+ settled)"], "Medium (25 settled)")

    def test_no_group_large_enough_says_so(self):
        cells = self._cells([_row("Total Games", "Low", "WIN", 0.9)] * 12)
        self.assertTrue(cells["Best bet type (20+ settled)"].startswith("n/a"))
        self.assertTrue(cells["Best confidence level (20+ settled)"].startswith("n/a"))


class PickTimeOdds(unittest.TestCase):
    """17 Nov 2026: pick-time market prices back on for tennis, closing-odds
    polling still off, the monthly reserve respected, ranked matching only."""

    EVENT = {"home_team": "Taylor Fritz", "away_team": "Thiago Agustin Tirante",
             "bookmakers": [{"markets": [{"key": "h2h", "outcomes": [
                 {"name": "Taylor Fritz", "price": 1.25},
                 {"name": "Thiago Agustin Tirante", "price": 4.10}]}]}]}

    def _pick(self, odds=1.30):
        return {"match": "Thiago Agustin Tirante vs Taylor Fritz", "bet_type": "Match Winner",
                "pick": "Taylor Fritz Win", "odds": odds}

    def _run(self, picks, exhausted=False, events=None):
        from unittest import mock
        import tennis_main as tm
        with mock.patch("usage_tracker.odds_budget_exhausted", return_value=exhausted), \
             mock.patch.object(tm, "fetch_active_tennis_sport_keys", return_value=["tennis_atp_x"]), \
             mock.patch.object(tm, "fetch_tennis_odds_events",
                               return_value=[self.EVENT] if events is None else events) as fetch:
            tm.enrich_tennis_picks_with_real_odds(picks)
        return fetch

    def test_switches(self):
        import tennis_main as tm
        self.assertTrue(tm.TENNIS_ODDS_API_ENABLED)
        self.assertFalse(tm.TENNIS_CLOSING_ODDS_ENABLED)

    def test_closing_odds_poller_makes_no_call(self):
        from unittest import mock
        import tennis_closing_odds as tco
        with mock.patch.object(tco, "get_unsettled_tennis_picks_with_start") as read, \
             mock.patch.object(tco, "fetch_tennis_odds_events") as fetch:
            tco.run_tennis_closing_odds_check()
        read.assert_not_called()
        fetch.assert_not_called()

    def test_market_price_attached_with_reversed_event_order(self):
        p = self._pick()
        self._run([p])
        self.assertEqual(p["market_odds"], 1.25)
        self.assertEqual(p["market_prob"], 80.0)

    def test_reserve_reached_means_no_billed_call(self):
        p = self._pick()
        fetch = self._run([p], exhausted=True)
        fetch.assert_not_called()
        self.assertNotIn("market_odds", p)

    def test_suspicious_price_is_dropped(self):
        p = self._pick(odds=4.50)  # 1.25 vs 4.50 is a 3.6x gap: a mismatch
        self._run([p])
        self.assertNotIn("market_odds", p)

    def test_h2h_side_is_ranked_not_first_match(self):
        from tennis_main import match_tennis_market_odds
        real = {"h2h": {"Juan Manuel Cerundolo": 2.40, "Francisco Cerundolo": 1.60}}
        pick = {"bet_type": "Match Winner", "pick": "Francisco Cerundolo Win"}
        self.assertEqual(match_tennis_market_odds(pick, real), 1.60)


class PickRules(unittest.TestCase):
    """New regime from 17 Nov 2026: no Handicap (games), no Total Games, no
    Match Winner at 2.00+ (on the price that will be paid); honest probability."""

    def _p(self, bet, odds, market=None, pick="A Win"):
        d = {"match": "A vs B", "bet_type": bet, "pick": pick, "odds": odds}
        if market:
            d["market_odds"] = market
        return d

    def test_cut_bet_types_are_dropped(self):
        from tennis_main import apply_tennis_pick_rules
        kept, dropped = apply_tennis_pick_rules([
            self._p("Handicap (games)", 1.85, pick="A -4.5"),
            self._p("Total Games", 1.90, pick="Over 21.5 Games"),
            self._p("Set Betting", 2.10, pick="A 2-0"),
        ])
        self.assertEqual([k["bet_type"] for k in kept], ["Set Betting"])
        self.assertEqual(len(dropped), 2)

    def test_match_winner_two_or_more_is_dropped(self):
        from tennis_main import apply_tennis_pick_rules
        kept, _ = apply_tennis_pick_rules([self._p("Match Winner", 2.00),
                                           self._p("Match Winner", 1.99)])
        self.assertEqual([k["odds"] for k in kept], [1.99])

    def test_market_price_decides_not_the_estimate(self):
        from tennis_main import apply_tennis_pick_rules
        kept, dropped = apply_tennis_pick_rules([
            self._p("Match Winner", 1.85, market=2.15),   # market says underdog
            self._p("Match Winner", 2.05, market=1.90),   # market says favourite
        ])
        self.assertEqual([k["market_odds"] for k in kept], [1.90])
        self.assertIn("market", dropped[0][1])

    def test_prompt_offers_only_the_two_markets_and_honest_probability(self):
        from tennis_main import TENNIS_SYSTEM_PROMPT as P
        self.assertNotIn("Handicap", P)
        self.assertNotIn("Total Games", P)
        self.assertNotIn("a value bet is precisely one where your probability", P)
        self.assertIn("2.00 or higher", P)
        self.assertIn("Do not derive it from the odds", P)


class TennisSingleModel(unittest.TestCase):
    """18 Dec 2026: Opus 5.5 is the ONLY tennis model. The Sonnet path and the
    TENNIS_MODEL switch are gone; every pick goes to 'Tennis Opus' and the
    legacy 'Tennis Picks' tab is read-only history."""

    FIXTURES = {"ATP": [_summary("Casper Ruud", "Joao Fonseca", 12, 30, 30001, 30002)]}
    TEXT = ('{"picks": [{"match": "Casper Ruud vs Joao Fonseca", "tour": "ATP", '
            '"bet_type": "Match Winner", "pick": "Casper Ruud Win", "odds": 1.6, '
            '"probability": 62, "confidence": "Medium", "reasoning": "x"}]}')

    def _message(self, stop="end_turn", model="claude-opus-5-5"):
        from types import SimpleNamespace as NS
        return NS(
            model=model, stop_reason=stop,
            usage=NS(input_tokens=1, output_tokens=1),
            content=[NS(type="thinking", thinking=""), NS(type="text", text=self.TEXT)],
        )

    def _call(self, stop="end_turn", served="claude-opus-5-5", env=None):
        import os
        from unittest import mock
        import tennis_main as tm
        with mock.patch.dict(os.environ, env or {}), \
             mock.patch.object(tm.claude.messages, "create",
                               return_value=self._message(stop, served)) as create, \
             mock.patch("usage_tracker.record_anthropic_usage"):
            picks = tm.analyse_tennis_with_claude(self.FIXTURES)
        return picks, create.call_args.kwargs

    def test_opus_call_shape(self):
        picks, kw = self._call()
        self.assertEqual(kw["model"], "claude-opus-5-5")
        self.assertEqual(kw["max_tokens"], 16000)
        self.assertEqual(kw["output_config"], {"effort": "high"})
        self.assertNotIn("temperature", kw)
        self.assertNotIn("extra_body", kw)       # no temperature 0 smuggled in
        self.assertNotIn("thinking", kw)         # always on; cannot be disabled
        # parsed from the first TEXT block, behind a thinking block
        self.assertEqual(picks[0]["pick"], "Casper Ruud Win")

    def test_the_old_env_switch_changes_nothing(self):
        _, kw = self._call(env={"TENNIS_MODEL": "claude-sonnet-4-6"})
        self.assertEqual(kw["model"], "claude-opus-5-5")

    def test_no_sonnet_path_left_in_the_tennis_code(self):
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        for name in ("tennis_main.py", "tennis_excel_tracker.py", "tennis_auto_results.py",
                     "tennis_calibration.py", "tennis_update_result.py"):
            src = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("claude-sonnet", src, name)
            self.assertNotIn('environ.get("TENNIS_MODEL")', src, name)

    def test_a_response_from_another_model_is_refused(self):
        with self.assertRaises(RuntimeError):
            self._call(served="claude-sonnet-4-6")

    def test_refusal_fails_the_run(self):
        with self.assertRaises(RuntimeError):
            self._call(stop="refusal")

    def test_opus_5_5_is_priced(self):
        from usage_tracker import ANTHROPIC_PRICING
        self.assertEqual(ANTHROPIC_PRICING["claude-opus-5-5"], (4.00, 20.00))

    def test_new_picks_go_to_tennis_opus_and_never_the_legacy_tab(self):
        import inspect
        import tennis_excel_tracker as tet
        default = inspect.signature(tet.log_tennis_pick).parameters["sheet_name"].default
        self.assertEqual(default, "Tennis Opus")
        with self.assertRaises(ValueError):
            tet.log_tennis_pick("A vs B", "Match Winner", "A Win", 1.5, "High",
                                sheet_name="Tennis Picks")

    def test_alert_text_never_names_the_model(self):
        from unittest import mock
        import tennis_main as tm
        with mock.patch.object(tm, "send_to_discord", return_value=True) as send:
            tm._notify_tennis_picks_failed(
                "the analysis could not be completed",
                detail="Error code: 400 - claude-opus-5-5 (Anthropic) rejected the request")
        text = send.call_args.kwargs["message"].lower()
        for word in ("claude", "opus", "anthropic", "sonnet"):
            self.assertNotIn(word, text)


def _pending(row=547, match="Franco Roncadelli vs Alan Magadan", pick="Franco Roncadelli Win",
             bet="Match Winner", day=(2026, 11, 13), ids="", start="", odds=1.62):
    """A row as get_pending_tennis_picks returns it."""
    from datetime import date
    return {"sheet_row": row, "date": date(*day), "match": match, "bet_type": bet,
            "pick": pick, "odds": odds, "odds_basis": "market", "start_utc": start,
            "player_ids": ids}


def _feed_match(day, p1, p2, result="6-3 6-4", rtype="completed", names=("A", "B")):
    return {"date": f"{day}T10:00:00.000Z", "player1Id": p1, "player2Id": p2,
            "player1": {"name": names[0]}, "player2": {"name": names[1]},
            "result": result, "result_type": rtype}


class StrandedPass(unittest.TestCase):
    """18 Dec 2026: pending rows older than LOOKBACK_DAYS were never revisited —
    4 legacy 'Tennis Picks' rows (13-16 Nov) and 3 'Tennis Opus' rows (22 Nov,
    Billie Jean King Cup dead rubbers) sat PENDING for weeks. A daily pass now
    settles each one on a CERTAIN answer only."""

    def setUp(self):
        import tennis_auto_results as tar
        self.tar = tar
        tar._last_stranded_pass = None
        tar._past_matches_cache.clear()

    def tearDown(self):
        self.tar._last_stranded_pass = None

    def _run(self, rows_by_tab, feeds, search=None):
        """Run the checker with stranded rows per tab, feeds by (tour, id), and
        search answers by name. Returns (stats, resolved, writes, pending mock)."""
        from unittest import mock
        tar = self.tar

        def pending(lookback, sheet_name, stranded=False):
            return list(rows_by_tab.get(sheet_name, [])) if stranded else []

        writes = []

        def write(row, result, pnl, sheet_name, note=None):
            writes.append((sheet_name, row, result, pnl, note))
            return True

        def get(path, params=None):
            if path == "/tennis/v2/search":
                return (search or {}).get(params["search"])
            pid = int(path.rsplit("/", 1)[1])
            return {"data": feeds.get(pid, [])}

        with mock.patch.object(tar, "get_pending_tennis_picks", side_effect=pending) as pend, \
             mock.patch.object(tar, "update_tennis_row_result", side_effect=write), \
             mock.patch.object(tar, "finalize_tennis_workbook"), \
             mock.patch.object(tar, "_tennis_get", side_effect=get), \
             mock.patch.object(tar.time, "sleep"):
            stats, resolved = tar.run_tennis_auto_results()
        return stats, resolved, writes, pend

    def _search(self, *players):
        return {name: {"data": [{"category": "player_atp",
                                 "result": [{"id": pid, "name": name}]}]}
                for name, pid in players}

    def test_ids_from_search_then_settled_from_the_feed(self):
        # Row 548: no stored ids; Moro Canas lost 6-7 4-6 on 13 Nov
        row = _pending(548, "Alejandro Moro Canas vs Pedro Vives Marcos",
                       "Alejandro Moro Canas Win")
        feed = [_feed_match("2026-11-13", 50511, 60625, "7-6(5) 6-4",
                            names=("Pedro Vives Marcos", "Alejandro Moro Canas"))]
        _, resolved, writes, _ = self._run(
            {"Tennis Picks": [row]}, {60625: feed, 50511: feed},
            search=self._search(("Alejandro Moro Canas", 60625), ("Pedro Vives Marcos", 50511)))
        self.assertEqual(writes[0][:4], ("Tennis Picks", 548, "LOSS", -1.0))
        self.assertIn("player search", writes[0][4])
        self.assertEqual(resolved[0]["tab"], "Tennis Picks")

    def test_retirement_in_the_feed_settles_void(self):
        row = _pending(559, "Eliakim Coulibaly vs Filippo Moroni", "Eliakim Coulibaly Win",
                       ids="atp:79634|70323", day=(2026, 11, 15))
        feed = [_feed_match("2026-11-15", 70323, 79634, "6-7(7) 5-2 ret.", "retired")]
        _, _, writes, _ = self._run({"Tennis Picks": [row]}, {79634: feed, 70323: feed})
        self.assertEqual(writes[0][2:4], ("VOID", 0.0))

    def test_not_played_when_both_feeds_reach_back_past_the_day(self):
        # Row 20, 'Tennis Opus': BJK Cup reverse singles, never played
        row = _pending(20, "Cori Gauff vs Anna Bondar", "Gauff 2-0", bet="Set Betting",
                       day=(2026, 11, 22), ids="wta:54663|31728",
                       start="2026-11-22T20:00:00.000Z")
        old = [_feed_match("2025-05-15", 54663, 999), _feed_match("2026-11-21", 54663, 888)]
        old2 = [_feed_match("2025-05-25", 31728, 777)]
        _, resolved, writes, _ = self._run({"Tennis Opus": [row]}, {54663: old, 31728: old2})
        self.assertEqual(writes[0][:4], ("Tennis Opus", 20, "VOID", 0.0))
        self.assertIn("not played", writes[0][4])
        self.assertIn("pick of 22-Nov-2026", resolved[0]["score_desc"])

    def test_a_short_feed_proves_nothing(self):
        row = _pending(20, "Cori Gauff vs Anna Bondar", "Gauff 2-0", bet="Set Betting",
                       day=(2026, 11, 22), ids="wta:54663|31728")
        short = [_feed_match("2026-11-25", 54663, 999)]   # starts after the match day
        _, resolved, writes, _ = self._run({"Tennis Opus": [row]},
                                           {54663: short, 31728: [_feed_match("2025-01-01", 31728, 1)]})
        self.assertEqual(writes, [])
        self.assertEqual(resolved, [])

    def test_a_postponed_meeting_blocks_the_not_played_void(self):
        row = _pending(563, "Stefano Travaglia vs Marvin Moeller", "Marvin Moeller Win",
                       day=(2026, 11, 16), ids="atp:12097|52968", start="2026-11-17T09:00:00.000Z")
        late = [_feed_match("2025-07-10", 12097, 1), _feed_match("2026-11-20", 12097, 52968)]
        _, _, writes, _ = self._run({"Tennis Picks": [row]},
                                    {12097: late, 52968: [_feed_match("2025-09-05", 52968, 2)]})
        self.assertEqual(writes, [])

    def test_an_ambiguous_name_is_never_guessed(self):
        row = _pending(559, "Eliakim Coulibaly vs Filippo Moroni", "Eliakim Coulibaly Win")
        two = {"data": [{"category": "player_atp", "result": [
            {"id": 1, "name": "Eliakim Coulibaly"}, {"id": 2, "name": "Eliakim Coulibaly"}]}]}
        _, _, writes, _ = self._run({"Tennis Picks": [row]}, {},
                                    search={"Eliakim Coulibaly": two,
                                            "Filippo Moroni": self._search(("Filippo Moroni", 3))["Filippo Moroni"]})
        self.assertEqual(writes, [])

    def test_the_pass_runs_once_a_day_over_both_tabs(self):
        _, _, _, pend = self._run({}, {})
        stranded = [c.kwargs["sheet_name"] for c in pend.call_args_list if c.kwargs.get("stranded")]
        self.assertEqual(sorted(stranded), ["Tennis Opus", "Tennis Picks"])
        regular = [c.kwargs["sheet_name"] for c in pend.call_args_list if not c.kwargs.get("stranded")]
        self.assertEqual(regular, ["Tennis Opus"])   # the legacy tab takes no new rows
        _, _, _, pend = self._run({}, {})              # same day: no second stranded pass
        self.assertFalse(any(c.kwargs.get("stranded") for c in pend.call_args_list))

    def test_a_failed_write_is_not_reported(self):
        from unittest import mock
        row = _pending(559, "Eliakim Coulibaly vs Filippo Moroni", "Eliakim Coulibaly Win",
                       ids="atp:79634|70323", day=(2026, 11, 15))
        feed = [_feed_match("2026-11-15", 70323, 79634, "6-7(7) 5-2 ret.", "retired")]
        tar = self.tar

        def pending(lookback, sheet_name, stranded=False):
            return [row] if stranded and sheet_name == "Tennis Picks" else []

        with mock.patch.object(tar, "get_pending_tennis_picks", side_effect=pending), \
             mock.patch.object(tar, "update_tennis_row_result", return_value=False), \
             mock.patch.object(tar, "finalize_tennis_workbook") as fin, \
             mock.patch.object(tar, "_tennis_get", return_value={"data": feed}), \
             mock.patch.object(tar.time, "sleep"):
            stats, resolved = tar.run_tennis_auto_results()
        self.assertEqual(resolved, [])
        self.assertEqual(stats["errors"], 1)
        fin.assert_not_called()


class ResultRouting(unittest.TestCase):
    """18 Dec 2026: 'tennis-results' carries 'Tennis Opus' results only; a late
    settlement in the legacy history tab is Sheet-only."""

    R = {"match": "A vs B", "bet_type": "Match Winner", "pick": "A Win", "odds": 1.5,
         "result": "WIN", "pnl": 0.5, "score_desc": "A won 6-3 6-4"}

    def test_opus_results_are_announced_legacy_ones_are_not(self):
        from tennis_auto_results import tennis_result_message
        self.assertIn("WIN", tennis_result_message({**self.R, "tab": "Tennis Opus"}))
        self.assertIsNone(tennis_result_message({**self.R, "tab": "Tennis Picks"}))

    def test_the_poller_posts_only_the_opus_row(self):
        import asyncio
        from unittest import mock
        import run_all
        resolved = [{**self.R, "tab": "Tennis Opus"},
                    {**self.R, "match": "C vs D", "tab": "Tennis Picks"}]
        with mock.patch.object(run_all, "run_tennis_auto_results", return_value=({}, resolved)), \
             mock.patch.object(run_all, "send_to_discord", return_value=True) as send:
            run_all._tennis_notified.clear()
            asyncio.run(run_all.tennis_live_results_check())
        self.assertEqual(send.call_count, 1)
        self.assertEqual(send.call_args.args[0], "tennis-results")
        self.assertIn("A vs B", send.call_args.args[1])
        for word in ("claude", "opus", "sonnet", "anthropic"):
            self.assertNotIn(word, send.call_args.args[1].lower())


class DailyOverview(unittest.TestCase):
    """19 Dec 2026: 'tennis-picks' opens each day with ONE overview embed of
    every pick of BOTH tiers, by start time (Brussels), in place of the PNG
    card; the per-pick embeds follow unchanged. An empty day posts the
    no-picks note instead."""

    NOW = "2026-12-19T11:30:00+00:00"  # 12:30 Brussels (CET, UTC+1) — the job's slot

    def _picks(self):
        # Deliberately NOT in start order; two tiers, one start unknown.
        return [
            {"match": "Casper Ruud vs Joao Fonseca", "start_utc": "2026-12-19T17:00:00.000Z",
             "bet_type": "Match Winner", "pick": "Casper Ruud Win", "odds": 1.9,
             "market_odds": 1.72, "confidence": "Medium", "rank_tier": "Top 150",
             "stake_display": "€4.10 · SIM", "kelly": {"stake": 4.1}, "reasoning": "r1"},
            {"match": "Arthur Rinderknech vs Brandon Nakashima", "start_utc": "",
             "bet_type": "Match Winner", "pick": "Arthur Rinderknech Win", "odds": 1.8,
             "confidence": "Medium", "rank_tier": "Top 150", "reasoning": "r2"},
            {"match": "Ann Li vs Elena Rybakina", "start_utc": "2026-12-19T12:00:00.000Z",
             "bet_type": "Match Winner", "pick": "Elena Rybakina Win", "odds": 1.45,
             "confidence": "High", "rank_tier": "Lower Ranked", "reasoning": "r3"},
            {"match": "Bryce Nakashima vs Quinn Vandecasteele",
             "start_utc": "2026-12-20T08:00:00.000Z", "bet_type": "Set Betting",
             "pick": "Bryce Nakashima 2-0", "odds": 3.1, "confidence": "Low",
             "rank_tier": "Lower Ranked", "reasoning": "r4"},
        ]

    def _embed(self, picks=None):
        from datetime import datetime
        import tennis_main as tm
        return tm.build_tennis_overview_embed(
            self._picks() if picks is None else picks, now=datetime.fromisoformat(self.NOW))

    def test_several_picks_sorted_by_start_time_with_brussels_times(self):
        lines = self._embed()["description"].split("\n")
        self.assertEqual(len(lines), 4)
        order = ["Ann Li vs Elena Rybakina", "Casper Ruud vs Joao Fonseca",
                 "Bryce Nakashima vs Quinn Vandecasteele",
                 "Arthur Rinderknech vs Brandon Nakashima"]
        for line, match in zip(lines, order):
            self.assertIn(f"**{match}**", line)
        self.assertIn("`13:00`", lines[0])      # 12:00 UTC → 13:00 CET
        self.assertIn("`18:00`", lines[1])
        self.assertIn("`Sun 09:00`", lines[2])  # tomorrow's match names its day
        self.assertIn("`TBC`", lines[3])        # unknown start goes last

    def test_each_line_has_pick_odds_and_confidence(self):
        lines = self._embed()["description"].split("\n")
        self.assertTrue(lines[0].startswith("🟢"))
        self.assertIn("Elena Rybakina Win @ 1.45 · High", lines[0])
        # The market price, never the estimate — same single figure as the embed
        self.assertIn("Casper Ruud Win @ 1.72 · Medium", lines[1])
        self.assertNotIn("1.9", lines[1])
        self.assertTrue(lines[1].startswith("🔵"))
        self.assertTrue(lines[2].startswith("🟠"))
        self.assertIn("Bryce Nakashima 2-0 @ 3.1 · Low", lines[2])

    def test_heading_colour_and_footer(self):
        import discord_bot
        e = self._embed()
        self.assertEqual(e["title"], "🎾 Tennis Picks — Sat 19 Dec 2026")
        self.assertEqual(e["color"], discord_bot._EMBED_COLORS["high"])
        self.assertIn("4 picks", e["footer"]["text"])
        one = self._embed([self._picks()[1]])
        self.assertEqual(one["color"], discord_bot._EMBED_COLORS["medium"])
        self.assertIn("1 pick ·", one["footer"]["text"])

    def test_no_stake_and_no_model_or_vendor_name(self):
        import json
        text = json.dumps(self._embed(), ensure_ascii=False).lower()
        for word in ("€", "sim", "stake", "kelly", "claude", "opus", "sonnet",
                     "anthropic", "r1", "reasoning"):
            self.assertNotIn(word, text)

    def test_summer_start_times_use_brussels_summer_time(self):
        from datetime import date, datetime, timezone
        import tennis_main as tm
        start = datetime(2026, 7, 10, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(tm._overview_time(start, date(2026, 7, 10)), "12:00")  # CEST

    def test_empty_day_posts_the_no_picks_note_instead(self):
        from unittest import mock
        import tennis_main as tm
        self.assertIsNone(self._embed([]))
        with mock.patch.object(tm, "send_to_discord", return_value=True) as send:
            self.assertTrue(tm.post_tennis_overview([]))
        send.assert_called_once_with("tennis-picks", message=tm.TENNIS_NO_PICKS_NOTE)
        self.assertIn("No picks today", tm.TENNIS_NO_PICKS_NOTE)

    def test_overview_goes_first_then_the_unchanged_embeds_and_no_card(self):
        from unittest import mock
        import tennis_main as tm
        picks = self._picks()
        with mock.patch.object(tm, "send_to_discord", return_value=True) as send:
            sent = tm.post_tennis_picks_to_discord(picks)
        self.assertEqual(sent, 4)  # pick embeds only; the overview is not counted
        calls = send.call_args_list
        self.assertEqual(calls[0].args[0], "tennis-picks")
        self.assertTrue(calls[0].kwargs["embed"]["title"].startswith("🎾 Tennis Picks"))
        self.assertEqual(calls[0].kwargs["embed"]["description"].count("\n"), 3)  # all 4
        for c in calls:
            self.assertNotIn("image_path", c.kwargs)
        top = [c for c in calls[1:] if c.args[0] == "tennis-picks"]
        self.assertEqual([c.kwargs["embed"] for c in top],
                         [tm._discord_tennis_pick_embed(p) for p in picks[:2]])
        low = [c for c in calls if c.args[0] == "tennis-picks-lower"]
        self.assertIn("Tennis Picks —", low[0].kwargs["message"])  # its header stays
        self.assertEqual([c.kwargs["embed"] for c in low[1:]],
                         [tm._discord_tennis_pick_embed(p) for p in picks[2:]])

    def _run_job(self, model_picks, tracked=True):
        import asyncio
        from unittest import mock
        import tennis_main as tm
        fixtures = {"ATP": [{"id": 1}]}
        with mock.patch.object(tm, "tennis_picks_exist_for_today", return_value=False), \
             mock.patch.object(tm, "fetch_upcoming_tennis_matches", return_value=fixtures), \
             mock.patch.object(tm, "build_tennis_fixture_summary", return_value={}), \
             mock.patch.object(tm, "enrich_tennis_context"), \
             mock.patch.object(tm, "analyse_tennis_with_claude", return_value=model_picks), \
             mock.patch.object(tm, "attach_fixture_context", return_value=True), \
             mock.patch.object(tm, "enrich_tennis_picks_with_real_odds"), \
             mock.patch.object(tm, "apply_tennis_pick_rules", side_effect=lambda p: (p, [])), \
             mock.patch.object(tm, "calculate_tennis_kelly_stake", return_value={"stake": 0}), \
             mock.patch.object(tm, "log_tennis_pick", return_value=tracked), \
             mock.patch.object(tm, "send_to_discord", return_value=True) as send:
            asyncio.run(tm.daily_tennis_picks_job())
        return send.call_args_list

    def test_job_empty_day_posts_only_the_note(self):
        import tennis_main as tm
        calls = self._run_job([])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, ("tennis-picks",))
        self.assertEqual(calls[0].kwargs, {"message": tm.TENNIS_NO_PICKS_NOTE})

    def test_job_all_already_tracked_says_no_new_picks(self):
        import tennis_main as tm
        calls = self._run_job(self._picks(), tracked=False)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].kwargs, {"message": tm.TENNIS_NO_NEW_PICKS_NOTE})

    def test_job_posts_overview_first_and_never_the_card(self):
        calls = self._run_job(self._picks())
        self.assertEqual(calls[0].args[0], "tennis-picks")
        self.assertIn("embed", calls[0].kwargs)
        self.assertTrue(calls[0].kwargs["embed"]["title"].startswith("🎾 Tennis Picks"))
        self.assertFalse(any("image_path" in c.kwargs for c in calls))


if __name__ == "__main__":
    unittest.main()
