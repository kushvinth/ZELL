import random
from unittest import TestCase

from app.simulation import db, study
from app.simulation.orchestrator import fork
from tests.base import Case
from tests.test_engine import FLOOD

BOATS = [{"cycle": 2, "event": "Rescue boats arrive for everyone."}]


class StatisticsTests(TestCase):
    def verdict(self, rng, effect, agents):
        """One experiment: the same people in three runs, with luck in every answer."""
        base = [rng.betavariate(2, 3) for _ in range(agents)]
        data = {}
        for run, shift in (("changed", effect), ("control", 0), ("rerun", 0)):
            # Agents talk to each other, so whole runs drift together as well.
            drift = [rng.gauss(0, 0.06) for _ in range(3)]
            data[run] = {
                str(i): {
                    cycle: {
                        "is_migrating": rng.random() < p + shift + drift[0],
                        "is_less_trusting": rng.random() < p + shift + drift[1],
                        "trust_change": "increase"
                        if rng.random() < p + shift + drift[2]
                        else "none",
                        "mood": None,
                    }
                    for cycle in (1, 2, 3)
                }
                for i, p in enumerate(base)
            }
        unchanged = [{"run_id": "control", "seed": 1}, {"run_id": "rerun", "seed": 2}]
        drift = study._drift(data, unchanged, [[1], [2], [3]])
        value = study.METRICS["leaving"][1]
        gaps, _, _ = study.paired(data["changed"], data["control"], [3], value)
        largest = drift.largest["leaving"]
        return study.judge(list(gaps.values()), largest, drift)["verdict"]

    def share_clear(self, seed, effect, agents, times=300):
        rng = random.Random(seed)
        found = [self.verdict(rng, effect, agents) for _ in range(times)]
        return found.count("clear") / times

    def test_chance_is_rarely_called_a_clear_difference(self):
        for agents in (8, 20, 60):
            with self.subTest(agents=agents):
                self.assertLess(self.share_clear(agents, 0, agents), 0.08)

    def test_a_large_effect_is_usually_found(self):
        self.assertGreater(self.share_clear(2, 0.6, 60, 150), 0.7)

    def test_the_interval_matches_students_t(self):
        # Against t tables, including the small samples where the table is used.
        for v, t in ((1, 12.706), (2, 4.303), (4, 2.776), (5, 2.571), (9, 2.262)):
            self.assertAlmostEqual(study.t_quantile(v), t, delta=0.01)
        gaps = [0.0, 1.0] * 5
        plain, wide = (
            study.interval(gaps, d) for d in (None, study.Drift({}, 4, 1, freedom=2))
        )
        half = 2.262 * (10 * 0.25 / 9) ** 0.5 / 10**0.5
        self.assertAlmostEqual(plain[1] - 0.5, half, delta=0.001)
        self.assertAlmostEqual((wide[1] - 0.5) / (plain[1] - 0.5), 2 * 4.303 / 2.262, 2)

    def test_verdicts(self):
        strong = [1.0] * 9 + [0.0]
        drifting = study.Drift({}, 4, 1, freedom=2)
        for gaps, drift, runs, expected in (
            ([], 0.1, None, "none"),
            ([1.0, 1.0], 0.1, None, "small"),
            ([0.0] * 10, 0.1, None, "same"),
            ([1.0, -1.0] * 5, None, None, "chance"),
            (strong, None, None, "unchecked"),
            (strong, 0.95, None, "chance"),
            (strong, 0.2, None, "clear"),
            ([1.0] * 7 + [0.0] * 3, 0.2, None, "clear"),
            ([1.0] * 7 + [0.0] * 3, 0.2, drifting, "chance"),
        ):
            with self.subTest(expected):
                self.assertEqual(study.judge(gaps, drift, runs)["verdict"], expected)


class ComparisonTests(Case):
    def setUp(self):
        super().setUp()
        self.people(40, countries=["France", "Japan"])
        self.parent = self.run_now(FLOOD, 4, 2026, conditions={"news": "off"})

    def test_a_real_effect_shows_up_with_its_control_and_drift(self):
        changed, rerun = self.fork_now(self.parent, 1, schedule=BOATS, label="Boats")
        result = study.compare(db.get_simulation_run(changed))
        leaving = result["effects"][0]
        self.assertEqual(leaving["metric"], "leaving")
        self.assertLess(leaving["effect"], -0.4)
        self.assertEqual(leaving["verdict"], "clear")
        self.assertIsNotNone(leaving["drift"])
        self.assertAlmostEqual(
            leaving["changed"] - leaving["control"], leaving["effect"], places=3
        )
        self.assertEqual(result["pairs"][0]["control_id"], self.parent)
        self.assertEqual(
            {a["run_id"] for a in result["arms"]}, {changed, rerun, self.parent}
        )
        self.assertEqual(result["reach"]["reached"], 40)
        self.assertEqual(
            [p["shared"] for p in result["curve"]], [True, False, False, False]
        )
        self.assertIn("low", result["curve"][2]["leaving"])
        self.assertEqual(result["change"]["added"][0]["event"], BOATS[0]["event"])
        self.assertTrue(result["people"][0]["flips"])
        countries = [g for g in result["groups"] if g["by"] == "Country"]
        self.assertEqual(sum(g["n"] for g in countries), 40)
        self.assertIn("without", study.sentence(leaving))
        # Averaging over the branch uses every later cycle.
        whole = study.compare(db.get_simulation_run(changed), "all")["effects"][0]
        self.assertEqual(whole["n"], 40)
        both = study.worlds(
            db.get_simulation_run(changed), result["people"][0]["agent_id"]
        )
        self.assertEqual(
            [c["shared"] for c in both["cycles"]], [True, False, False, False]
        )
        self.assertEqual(
            both["cycles"][0]["changed"]["action"],
            both["cycles"][0]["control"]["action"],
        )

    def test_options_are_measured_against_the_control_and_each_other(self):
        japan = [{**BOATS[0], "audience": {"countries": ["Japan"]}}]
        (everyone, _), (some,) = (
            self.fork_now(self.parent, 1, schedule=s, label=name)
            for s, name in ((BOATS, "Boats"), (japan, "Boats for Japan"))
        )
        parent = db.get_simulation_run(self.parent)
        found = study.options(parent)
        self.assertEqual([o["run_id"] for o in found["options"]], [everyone, some])
        for option in found["options"]:
            alone = study.compare(db.get_simulation_run(option["run_id"]))
            self.assertEqual(option["effects"], alone["effects"])
            self.assertEqual((option["agents"], option["cycle"]), (40, 4))
        self.assertRegex(found["finding"], r"of 2 options differs? clearly from the un")
        first, second = (o["effects"][0]["effect"] for o in found["options"])
        direct = study.options(parent, against=some)
        self.assertEqual([o["label"] for o in direct["options"]], ["Boats"])
        self.assertAlmostEqual(
            direct["options"][0]["effects"][0]["effect"], first - second, places=3
        )
        self.assertIn("“Boats for Japan”", direct["finding"])
        with self.assertRaises(db.NotFound):
            study.options(parent, against=self.parent)

    def test_untouched_agents_repeat_themselves(self):
        only_japan = [{**BOATS[0], "audience": {"countries": ["Japan"]}}]
        ahead = fork(self.parent, 1, schedule=only_japan, reruns=0)
        self.engine.execute(ahead[0])
        result = study.compare(db.get_simulation_run(ahead[0]))
        self.assertEqual(result["repeatable"], 1.0)
        self.assertGreater(result["reach"]["via"]["contact"], 0)
        self.assertEqual(result["effects"][0]["drift"], None)
        self.assertIn("only one unchanged run", result["notes"][0])

    def test_a_branch_that_has_not_run_yet_says_so_instead_of_guessing(self):
        changed, rerun = fork(
            self.parent, 2, until=3, schedule=[{"cycle": 3, "event": "Boats"}]
        )
        result = study.compare(db.get_simulation_run(changed))
        self.assertEqual((result["effects"], result["cycle"]), ([], 2))
        self.engine.execute(changed)
        result = study.compare(db.get_simulation_run(rerun))
        self.assertEqual(result["cycle"], 3)
        self.assertEqual(len(result["effects"]), 4)

    def test_repeats_get_their_own_matching_controls(self):
        ids = self.fork_now(
            self.parent, 1, until=2, schedule=BOATS, repeats=2, reruns=1
        )
        arms = [db.get_simulation_run(i) for i in ids]
        self.assertEqual([a["arm"] for a in arms], ["changed", "changed", "unchanged"])
        result = study.compare(arms[0])
        self.assertEqual(len(result["pairs"]), 2)
        self.assertEqual(result["pairs"][1]["control_id"], ids[2])
        # A second experiment at the same point reuses the finished rerun.
        again = fork(
            self.parent, 1, until=2, schedule=[{"cycle": 2, "event": "Boats, later."}]
        )
        self.assertEqual(len(again), 1)

    def test_changing_only_who_is_told_first_is_a_change_too(self):
        later = {**BOATS[0], "cycle": 3}
        parent = self.run_now(FLOOD, 3, 2026, schedule=[later])
        japan = [{**later, "audience": {"countries": ["Japan"], "share": 0.5}}]
        (changed,) = self.fork_now(parent, 2, schedule=japan, reruns=0)
        run = db.get_simulation_run(changed)
        change = study.compare(run)["change"]
        self.assertEqual((change["added"], change["removed"]), ([], []))
        self.assertEqual(run["label"], f"Told to Japan (50%): {BOATS[0]['event'][:-1]}")
        self.assertEqual(
            study.changes(change, "week"),
            [f"“{BOATS[0]['event']}” was told to Japan (50%) instead of everyone."],
        )
        self.assertLess(study.compare(run)["reach"]["reached"], 40)

    def test_a_changed_condition_counts_as_the_change(self):
        (changed, *_) = self.fork_now(
            self.parent, 1, until=2, conditions={"news": "alarming"}
        )
        result = study.compare(db.get_simulation_run(changed))
        self.assertEqual(result["change"]["conditions"], {"news": ["off", "alarming"]})
        self.assertEqual(db.get_simulation_run(changed)["label"], "News alarming")
        self.assertIsNone(result["reach"])
        self.assertIsNone(result["repeatable"])
