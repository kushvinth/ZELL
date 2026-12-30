"""Running a study again with other people."""

from app.services import bundle, report
from app.simulation import db, study
from app.simulation.orchestrator import RunError, repeat
from tests.base import Case
from tests.test_engine import FLOOD
from tests.test_study import BOATS


class RepeatTests(Case):
    def setUp(self):
        super().setUp()
        self.first = self.people(14, countries=["France", "Japan"], min_age=30)
        db.save_persona(self.first[0]["id"], {"Background": "You fish."})
        self.parent = self.run_now(FLOOD, 3, 2026, label="Flood")
        self.changed, _ = self.fork_now(self.parent, 1, schedule=BOATS, label="Boats")
        self.later = self.fork_now(
            self.changed, 2, conditions={"news": "off"}, label="No news", reruns=0
        )[0]

    def finish(self, run_ids):
        for run_id in run_ids:
            self.engine._stop.clear()  # As the line does between runs.
            self.engine.execute(run_id)
        return [db.get_simulation_run(i) for i in run_ids]

    def test_everything_but_the_people_stays_the_same(self):
        ids = repeat(self.parent, 20, seed=9)
        with self.assertRaises(RunError):  # Not while its people are being drawn.
            repeat(self.parent, 2)
        runs = self.finish(ids)
        self.assertEqual({r["status"] for r in runs}, {"completed"})
        old, new = db.get_simulation_run(self.parent), runs[0]
        for key in ("schedule", "conditions", "model", "temperature", "year", "cycles"):
            self.assertEqual(old[key], new[key])
        self.assertEqual(new["label"], "Repeat of Flood")
        names = {r["label"]: r for r in runs if r["arm"] == "changed"}
        self.assertEqual(list(names), ["Boats", "No news"])
        self.assertEqual(names["No news"]["parent_run_id"], names["Boats"]["run_id"])
        self.assertEqual(names["Boats"]["repeat_of"], self.changed)
        self.assertEqual(names["No news"]["repeat_of"], self.later)

        people = db.load_checkpoint(ids[0], 0)["agents"]
        self.assertEqual(len(people), 20)
        self.assertFalse(people.keys() & {a["id"] for a in self.first})
        self.assertEqual({p["country"] for p in people.values()}, {"France", "Japan"})
        self.assertGreaterEqual(min(p["age"] for p in people.values()), 30)
        # The first group had written characters, so this one does too.
        self.assertTrue(
            all("Background text." in p["persona"] for p in people.values())
        )
        self.assertEqual(len(db.list_agent_rows()), 14)

    def test_repeats_are_judged_apart_and_together(self):
        made = repeat(self.changed, 40, seed=9)
        self.assertNotIn("No news", [db.get_simulation_run(i)["label"] for i in made])
        self.finish(made)
        again = db.get_simulation_run(made[1])
        for run in (db.get_simulation_run(self.changed), again):
            found = study.repeats(run)
            self.assertEqual(
                [(s["run_id"], s["people"]) for s in found["studies"]],
                [(self.changed, 14), (made[1], 40)],
            )
        both = found["together"]
        self.assertEqual(both["people"], 54)
        first, second = (s["effects"][0] for s in found["studies"])
        leaving = both["effects"][0]
        self.assertAlmostEqual(
            leaving["effect"], (14 * first["effect"] + 40 * second["effect"]) / 54, 3
        )
        self.assertAlmostEqual(
            leaving["changed"] - leaving["control"], leaving["effect"], places=3
        )
        self.assertLess(leaving["drift"], max(first["drift"], second["drift"]) + 1e-9)
        self.assertEqual(leaving["verdict"], "clear")
        self.assertIn("Leaving home fell by", both["finding"])
        self.assertEqual(leaving["agree"], 2)
        # A repeat of a repeat belongs to the same study.
        third = repeat(made[1], 8, seed=4)
        self.assertEqual(db.get_simulation_run(third[1])["repeat_of"], self.changed)
        self.assertEqual(db.get_simulation_run(third[0])["label"], "Repeat 2 of Flood")
        self.assertIsNone(study.repeats(db.get_simulation_run(self.later))["together"])

    def test_reports_carry_the_repeats_and_a_copied_file_is_not_one(self):
        made = repeat(self.changed, 20, seed=9)
        self.finish(made)
        built = report.build(self.changed)
        table = next(
            b
            for b in built.blocks
            if isinstance(b, report.Table) and b.head[0] == "Study"
        )
        self.assertEqual(
            [r[:2] for r in table.rows],
            [["Flood", "14"], ["Repeat of Flood", "20"], ["Everyone together", "34"]],
        )
        self.assertIn("Over all 34 people, ", built.summary)
        self.assertRegex(built.summary, r"\d of 2 studies points? the same way on ")
        self.assertGreater(len(report.to_pdf(built)), 10_000)
        alone = report.to_markdown(report.build(self.later))
        self.assertNotIn("With other people", alone)

        data = bundle.pack(made[0])
        db.delete_runs(
            [made[-1]]
        )  # Part of it is gone, so opening the file adds a copy.
        self.assertFalse(bundle.unpack(data)["existing"])
        found = study.repeats(db.get_simulation_run(self.changed))
        self.assertEqual([s["people"] for s in found["studies"]], [14, 20])

    def test_a_stopped_repeat_picks_up_where_it_was(self):
        ids = repeat(self.changed, 12, seed=9)
        self.model.down = True
        runs = self.finish(ids)
        self.assertEqual({r["status"] for r in runs}, {"failed"})
        self.assertIn("Resume that one first", runs[1]["error"])
        self.model.down = False
        self.assertEqual({r["status"] for r in self.finish(ids)}, {"completed"})
        # Stopping a run in line takes the branches that need it out as well.
        waiting = repeat(self.changed, 12, seed=8)
        self.engine._line.extend(waiting)
        self.assertTrue(self.engine.stop(waiting[0]))
        self.assertEqual(
            {db.get_simulation_run(i)["status"] for i in waiting}, {"stopped"}
        )
