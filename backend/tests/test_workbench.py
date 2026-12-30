import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from app.services import notebook, report, search, workbench
from app.simulation import db
from tests.base import Case
from tests.test_engine import FLOOD
from tests.test_study import BOATS


SHELTER = "I find shelter at the school by the river."


def pointing(*passages):
    """A model that answers by pointing at records and copying words from them."""
    model = Mock()
    model.config.model = "test-only"
    model.generate_json.return_value = {
        "passages": [{"ref": ref, "words": words} for ref, words in passages]
    }
    return model


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(db, "DB_PATH", Path(tmp.name) / "study.db"))
        self.enterContext(
            patch.object(
                workbench, "get_search_index", return_value=search.TFIDFIndex()
            )
        )
        db.init_db()
        self.run = db.create_simulation_run("Evacuation", 2026, 3, 2)
        self.other = db.create_simulation_run("Flood", 2025, 1, 1)
        for run, agent, cycle in [
            (self.run, "a", 1),
            (self.run, "a", 3),
            (self.run, "b", 1),
            (self.other, "a", 1),
        ]:
            record = db.save_agent_response(
                run,
                agent,
                agent.upper(),
                "Teacher",
                "Lima",
                cycle,
                {
                    "action": SHELTER,
                    "is_migrating": cycle == 3,
                    "is_less_trusting": agent == "b",
                },
            )
            workbench.get_search_index().add_document(
                str(record),
                SHELTER,
                {"run_id": run, "agent_id": agent, "response_id": record},
            )
        for cycle in (None, 1):
            db.save_agent_relationship(
                self.run, "a", "A", "b", "B", "peer", cycle=cycle
            )

    def test_selection_precedes_ranking_and_sampling(self):
        data = workbench.evidence(self.run, "shelter", "a", 1)
        self.assertEqual(data["run"], db.get_simulation_run(self.run))
        self.assertEqual(data["responses"], 2)
        self.assertEqual(data["respondents"], 1)
        self.assertEqual(data["link_count"], 1)
        self.assertEqual(data["related_edges"][0]["cycle"], 1)
        self.assertEqual([r["cycle"] for r in data["cycles"]], [1, 3])
        self.assertEqual(data["cycles"][1]["migrating"], 1)
        self.assertEqual([s["score"] is None for s in data["sources"]], [False, True])
        self.assertEqual(data["sources"][0]["meta"]["agent_name"], "A")
        self.assertEqual(data["sources"][0]["meta"]["run_id"], self.run)
        self.assertEqual(
            workbench.evidence(self.run, "shelter", "b", 1)["sources"][0]["meta"][
                "agent_name"
            ],
            "B",
        )
        self.assertEqual(
            workbench.evidence(self.run, "shelter", None, 1)["cycles"][0]["trust_fell"],
            1,
        )

    def test_changes_require_same_agent_and_adjacent_cycles(self):
        self.assertEqual(workbench.evidence(self.run, "q", None, 1)["changes"], [])
        db.save_agent_response(
            self.run, "a", "A", "Teacher", "Lima", 2, {"is_less_trusting": True}
        )
        changes = workbench.evidence(self.run, "q", None, 1)["changes"]
        self.assertEqual([r["paired"] for r in changes], [1, 1])
        self.assertEqual(changes[0]["new_declines"], 1)
        self.assertEqual(changes[1]["entered"], 1)
        db.save_agent_response(self.run, "a", "A", "Teacher", "Lima", 2, {})
        self.assertEqual(workbench.evidence(self.run, "q", None, 1)["changes"], [])

    def test_missing_agent_does_not_broaden_or_generate(self):
        factory = Mock()
        result = workbench.summarize(
            workbench.evidence(self.run, "shelter", "absent", 2), "shelter", factory
        )
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["related_edges"], [])
        factory.assert_not_called()
        with self.assertRaises(LookupError):
            workbench.evidence("unknown", "q", None, 2)

    def ask(self, query, model=None, limit=4):
        """Agent A looked for shelter in weeks 1 and 3."""
        data = workbench.evidence(self.run, query, "a", limit)
        return workbench.summarize(data, query, lambda: model)

    def test_recent_answers_stand_in_when_nothing_matches(self):
        data = self.ask("unrelated", limit=1)
        self.assertEqual([s["score"] for s in data["sources"]], [None])
        self.assertEqual(data["sources"][0]["meta"]["cycle"], 3)
        self.assertIn("recent examples", " ".join(data["limitations"]))
        # They aren't mixed with answers that do match.
        with patch.object(
            search.TFIDFIndex,
            "search",
            lambda index, *a, search=search.TFIDFIndex.search, **k: search(
                index, *a, **k
            )[:1],
        ):
            data = self.ask("shelter")
        self.assertEqual([s["score"] is None for s in data["sources"]], [False])
        self.assertNotIn("recent examples", " ".join(data["limitations"]))

    def test_a_model_only_points_at_what_is_there(self):
        counted = "Leaving home: week 3 [C3]. Lost trust: never."
        for said, kept in [
            ("I find SHELTER, at the school", "I find shelter at the school"),
            ("He finds shelter at the school by a lake", "shelter at the school by"),
            ("I stole a boat and left at the school", ""),
            (None, ""),
        ]:
            result = self.ask("shelter", pointing(("R1", said)))
            self.assertEqual(result["picked"], [{"ref": "R1", "words": kept}])
            self.assertEqual(result["method"], "model")
            self.assertEqual(result["response"], counted)

    def test_words_go_to_the_person_who_said_them(self):
        db.save_agent_response(
            self.run,
            "a",
            "A",
            "Teacher",
            "Lima",
            2,
            {"action": "I sell the old piano."},
        )
        data = self.ask("shelter", pointing(("R1", "I sell the old piano")))
        self.assertEqual(
            data["picked"], [{"ref": "R3", "words": "I sell the old piano"}]
        )
        self.assertEqual(data["sources"][0]["meta"]["cycle"], 2)

    def test_records_that_dont_exist_are_no_answer(self):
        for ref in ("C1", "R9", None, {}):
            result = self.ask("shelter", pointing((ref, "I took a boat to the island")))
            self.assertEqual((result["method"], result["picked"]), ("records", []))
            self.assertIn("The model couldn't choose", result["limitations"][-1])

    def test_what_a_model_points_at_comes_first(self):
        first, second = (s["meta"] for s in self.ask("shelter")["sources"])
        data = self.ask("shelter", pointing(("R2", ""), ("R2", ""), ("R1", "")))
        self.assertEqual([p["ref"] for p in data["picked"]], ["R2", "R1"])
        self.assertEqual([s["meta"] for s in data["sources"]], [second, first])
        # It can find an answer that shares no word with the question.
        data = self.ask("Where did they sleep?", pointing(("R2", "")))
        self.assertEqual([s["ref"] for s in data["sources"]], ["R2"])
        self.assertNotIn("recent examples", " ".join(data["limitations"]))


class BranchTests(Case):
    """A question about a branch is answered from both of its timelines."""

    def setUp(self):
        super().setUp()
        self.people(40, countries=["France", "Japan"])
        self.parent = self.run_now(FLOOD, 3, 2026, conditions={"news": "off"})
        self.changed = self.fork_now(self.parent, 1, schedule=BOATS)[0]

    def ask(self, model=None, agent=None, run=None):
        return notebook.ask(
            run or self.changed, "Why did fewer leave?", agent, 4, lambda: model
        )

    def test_the_model_sees_both_timelines(self):
        model = pointing(("P2", "The water is rising too fast."))
        data = self.ask(model)["evidence"]
        prompt = model.generate_json.call_args[0][1]
        self.assertEqual(data["method"], "model")
        both = data["comparison"]
        found = {"ref": "P2", "words": "The water is rising too fast"}
        self.assertEqual(data["picked"], [found])
        self.assertEqual([p["ref"] for p in both["pairs"]][:3], ["P2", "P1", "P3"])
        finding, turned = data["response"].split("\n\n")
        self.assertEqual(finding, f"{both['finding']} [E1].")
        leaving = re.search(
            r"(?m)^- Leaving home only without it: (.+) and \d+ more\.$", turned
        )
        self.assertIsNotNone(leaving)
        named = leaving.group(1).split(", ")
        self.assertEqual(len(named), 4)
        pairs = {p["ref"]: p for p in both["pairs"]}
        for person in named:
            ref, _, name = person.removeprefix("[").partition("] ")
            self.assertEqual(name, pairs[ref]["name"])
            self.assertTrue(pairs[ref]["changed"]["state"].startswith("Staying"))
            self.assertTrue(pairs[ref]["control"]["state"].startswith("Leaving for"))
        self.assertRegex(both["finding"], r"^Leaving home fell by \d+ points$")
        self.assertEqual([e["ref"] for e in both["effects"]], ["E1", "E2", "E3", "E4"])
        self.assertEqual(len(both["pairs"]), 6)
        self.assertTrue(both["pairs"][0]["changed"]["state"].startswith("Staying"))
        self.assertTrue(both["pairs"][0]["control"]["state"].startswith("Leaving for"))
        for part in (
            "Rescue boats",
            "With the change: Staying",
            "Without it: Leaving for",
        ):
            self.assertIn(part, prompt)

    def test_no_model_is_blamed_when_none_was_asked(self):
        def notes(model):
            data = notebook.ask(self.changed, "Why?", None, 4, lambda: model)
            return " ".join(data["evidence"]["limitations"])

        self.assertNotIn("The model", notes(None))
        self.assertIn("The model couldn't choose", notes(pointing((None, ""))))

    def test_without_a_model_the_result_comes_first(self):
        data = self.ask()["evidence"]
        self.assertEqual(data["method"], "records")
        first = data["response"].splitlines()[0]
        self.assertEqual(first, f"{data['comparison']['finding']} [E1].")

    def test_one_person_is_compared_with_themselves(self):
        person = self.ask()["evidence"]["comparison"]["pairs"][0]
        data = self.ask(agent=person["agent_id"])["evidence"]
        self.assertEqual(data["comparison"]["effects"], [])
        self.assertEqual(
            [p["agent_id"] for p in data["comparison"]["pairs"]], [person["agent_id"]]
        )
        self.assertIn("With the change: Staying", data["response"])

    def test_a_run_without_a_change_has_nothing_to_compare(self):
        data = self.ask(run=self.parent)["evidence"]
        self.assertIsNone(data["comparison"])
        self.assertRegex(
            data["response"],
            r"^From week 1 \[C1\] to week 3 \[C3\], the share of people leaving home "
            r"(went from \d+% to|stayed at) \d+%, and the share losing trust "
            r"(went from \d+% to|stayed at) \d+%\.$",
        )

    def test_the_export_has_the_comparison(self):
        finding = self.ask(pointing(("P1", "The water is rising too fast.")))
        text = report.to_markdown(notebook.to_report([finding]))
        for part in (
            "[E1] Leaving home",
            "Clear difference",
            "[P1] ",
            "Without the change",
        ):
            self.assertIn(part, text)
