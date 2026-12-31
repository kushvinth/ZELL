"""Run analysis, talking to agents, exports and study files."""

import csv
import gzip
import io
import json
import re
import time
from collections import Counter

from app.services import analysis, bundle, notebook, report, talk
from app.services.population import from_description
from app.simulation import db
from app.simulation.orchestrator import RunError
from tests.base import Case
from tests.test_engine import FLOOD
from tests.test_study import BOATS


class Recorded(Case):
    def setUp(self):
        super().setUp()
        self.agents = self.people(14, countries=["France", "Japan"])
        self.parent = self.run_now(FLOOD, 3, 2026)
        self.changed, self.rerun = self.fork_now(
            self.parent, 1, schedule=BOATS, label="Boats"
        )


class AnalysisTests(Recorded):
    def test_frames_cover_everyone_and_place_destinations(self):
        data = analysis.frames(self.changed)
        self.assertEqual([f["cycle"] for f in data["frames"]], [1, 2, 3])
        self.assertEqual(len(data["agents"]), 14)
        states = [s for f in data["frames"] for s in f["states"].values()]
        self.assertEqual([p["name"] for p in data["places"]], ["Lyon"])
        self.assertTrue(all((s[4] == 0) == bool(s[2]) for s in states))

    def test_spread_adds_up_and_chains_start_at_the_announcement(self):
        run = self.run_now(
            "",
            4,
            2026,
            schedule=[{"cycle": 1, "event": FLOOD, "audience": {"share": 0.2}}],
            conditions={"news": "off"},
            seed=3,
        )
        event = analysis.spread(run)["events"][0]
        counted = sum(c[v] for c in event["curve"] for v in ("told", "contact", "news"))
        self.assertEqual(counted, event["reached"])
        self.assertGreater(len(event["chain"]), 1)
        self.assertEqual(event["chain"][0]["via"], "told")
        for a, b in zip(event["chain"], event["chain"][1:]):
            self.assertEqual(b["from"], a["agent_id"])
            self.assertGreater(b["cycle"], a["cycle"])

    def test_health_flags_copies_and_loops(self):
        self.assertTrue(
            all(c["ok"] for c in analysis.health(self.parent)["checks"][:2])
        )
        with db.connect() as conn:
            conn.execute(
                "UPDATE agent_responses SET action='Stay at home and wait', emotion='calm'"
            )
        checks = {c["key"]: c["ok"] for c in analysis.health(self.parent)["checks"]}
        self.assertEqual(
            checks,
            {"coverage": True, "sameness": False, "one_note": False, "loops": False},
        )
        self.assertEqual(
            analysis.health(db.create_simulation_run("Empty", 2026, 1, 1))["checks"], []
        )


class TalkTests(Recorded):
    def test_interviews_remember_the_conversation_and_leave_the_run_alone(self):
        before = db.load_checkpoint(self.parent, 2)
        agent = self.agents[0]["id"]
        talk.interview(agent, "Are you leaving?", self.parent, 2)
        talk.interview(agent, "Why?", self.parent, 2)
        talk.interview(agent, "And now?", self.parent, 3)
        self.assertEqual(db.load_checkpoint(self.parent, 2), before)
        saved = db.get_interviews(agent, self.parent)
        self.assertEqual([i["cycle"] for i in saved], [2, 2, 3])
        self.assertIn(FLOOD, self.model.prompts[-1][0])
        with self.assertRaises(RunError):
            talk.interview("nobody", "Hi", self.parent, 1)
        self.assertIsNone(talk.interview(agent, "Hello", None, None)["run_id"])

    def wait(self, poll_id):
        for _ in range(200):
            poll = db.get_poll(poll_id)
            if poll["status"] not in ("queued", "running"):
                return poll
            time.sleep(0.02)
        self.fail("The poll didn't finish.")

    def test_polls_shuffle_options_and_reach_the_same_people_in_both_timelines(self):
        audience = {"count": 8}
        ids = [
            talk.pollster.ask(
                "Will you go?", ["Yes", "No", "Not sure"], run, 3, audience
            )
            for run in (self.changed, self.parent)
        ]
        done = [self.wait(i) for i in ids]
        self.assertEqual([p["status"] for p in done], ["completed"] * 2)
        first, second = ([a["agent_id"] for a in db.get_poll_answers(i)] for i in ids)
        self.assertEqual(first, second)
        # The stand-in model always takes the first option, so order alone decides.
        results = talk.tally(done[0])["results"]
        self.assertGreater(sum(r["count"] > 0 for r in results), 1)
        self.assertEqual(sum(r["count"] for r in results), 8)
        for run in (self.changed, self.parent):
            talk.interview(first[0], "What now?", run, 3)
        built = notebook.to_report(notebook.entries(self.parent))
        for text in (report.to_markdown(built), report.to_html(built)):
            self.assertIn("8 agents who answered in both timelines", text)
            self.assertIn("the same question in both timelines", text)
        heads = [b.head for b in built.blocks if isinstance(b, report.Table)]
        self.assertIn(["Person", "With the change", "Without it"], heads)
        for options in (["Yes"], ["Yes", "yes"], [" ", "No"]):
            with self.subTest(options), self.assertRaises(RunError):
                talk.pollster.ask("Q", options, self.parent)
        with self.assertRaisesRegex(RunError, "Nobody"):
            talk.pollster.ask(
                "Q", ["Yes", "No"], self.parent, audience={"countries": ["Peru"]}
            )

    def test_small_shares_get_honest_intervals(self):
        self.assertEqual(talk.wilson(0, 0), (0.0, 1.0))
        low, high = talk.wilson(0, 10)
        self.assertEqual(low, 0)
        self.assertAlmostEqual(high, 0.278, places=3)

    def test_suggestions_and_descriptions_drop_what_makes_no_sense(self):
        self.assertEqual(
            talk.suggest(None, None, 2026), ["The bridge closes.", "Fuel is rationed."]
        )
        self.assertEqual(len(talk.suggest(self.parent, 1, 2026)), 2)
        wish = from_description("twelve older nurses in Japan and Narnia")
        self.assertEqual(
            (wish["countries"], wish["min_age"], wish["max_age"]), (["Japan"], 30, 70)
        )


class ExportTests(Recorded):
    def test_every_format_carries_the_comparison(self):
        built = report.build(self.changed)
        for text in (
            report.to_markdown(built),
            report.to_html(built),
            report.to_latex(built),
        ):
            self.assertIn("What the change did", text)
            self.assertIn("Leaving home", text)
            self.assertIn("The same people in both timelines", text)
            self.assertIn("their history was split in two", text)
        self.assertTrue(report.to_pdf(built).startswith(b"%PDF"))
        self.assertNotIn(
            "What the change did", report.to_markdown(report.build(self.parent))
        )
        empty = db.create_simulation_run("Nothing yet", 2026, 1, 1)
        self.assertIn("Nothing yet", report.to_html(report.build(empty)))
        self.assertTrue(report.to_pdf(report.build(empty)).startswith(b"%PDF"))

    def test_pdf_pages_cope_with_awkward_text(self):
        endless = "x" * 600
        rows = [["1", endless], *([["2", "word " * 60]] * 40)]
        tables = [
            report.Table(["No.", "Text"], rows, "Caption " * 40),
            report.Table(["Empty"], [], ""),
        ]
        text = [report.Heading("H"), report.Text(endless), report.Quote("", "एक गाँव")]
        pdf = report.to_pdf(report.Report("Title " * 40, "", [*text, *tables]))
        self.assertGreater(pdf.count(b"/Type /Page "), 3)
        needed, widths = report._columns(tables[0], 9, 6, 0.2)
        self.assertEqual(widths[0], needed[0])
        self.assertAlmostEqual(sum(widths) + 0.2, 6)

    def test_text_from_a_model_cannot_break_out(self):
        self.assertEqual(
            report.tex(r"50% of $5 {a_b} \input{x}"),
            r"50\% of \$5 \{a\_b\} \textbackslash{}input\{x\}",
        )
        table = report.Table(["Option"], [["[1cm] Boats"], ["* Boats"]], "")
        written = report.to_latex(report.Report("", "", [table]))
        self.assertNotRegex(written, r"\\\\\s*[*\[]")
        db.update_run(self.parent, label="<script>alert(1)</script>")
        page = report.to_html(report.build(self.parent))
        self.assertNotIn("<script", page)
        with db.connect() as conn:
            conn.execute("UPDATE agent_responses SET action='=HYPERLINK(1)'")
        rows = list(csv.DictReader(io.StringIO(report.to_csv(self.parent))))
        self.assertEqual({r["action"] for r in rows}, {"'=HYPERLINK(1)"})

    def test_the_report_of_an_original_compares_its_options(self):
        japan = [{**BOATS[0], "audience": {"countries": ["Japan"]}}]
        self.fork_now(self.parent, 1, schedule=japan, label="Boats for Japan")
        built = report.build(self.parent)
        headings = [b.text for b in built.blocks if isinstance(b, report.Heading)]
        self.assertIn("What was tried", headings)
        table = next(
            b
            for b in built.blocks
            if isinstance(b, report.Table) and b.head[0] == "Option"
        )
        self.assertEqual([r[0] for r in table.rows], ["Boats", "Boats for Japan"])
        self.assertIn("2 options were then tried.", built.summary)
        self.assertIn("Boats for Japan", report.to_latex(built))
        self.assertGreater(len(report.to_pdf(built)), 10_000)

    def test_data_exports_stack_every_timeline(self):
        rows = list(csv.DictReader(io.StringIO(report.to_csv(self.changed))))
        self.assertEqual({r["study_arm"] for r in rows}, {"changed", "unchanged"})
        self.assertEqual(len(rows), 14 * 3 * 3)
        self.assertIn(rows[0]["trait_risk"], ("cautious", "balanced", "bold"))
        # The original brings everything branched from it.
        lines = [json.loads(line) for line in report.to_jsonl(self.parent).splitlines()]
        self.assertEqual(
            Counter(r["study_arm"] for r in lines),
            dict.fromkeys(("original", "changed", "unchanged"), 14 * 3),
        )
        self.assertEqual({r["cycle"] for r in lines if r["after_branch"]}, {2, 3})

    def test_a_study_file_restores_everything(self):
        talk.interview(self.agents[0]["id"], "Hi?", self.changed, 2)
        data = bundle.pack(self.changed)
        self.assertTrue(bundle.unpack(data)["existing"])
        before = report.to_csv(self.changed)
        ids = [self.parent, self.changed, self.rerun]
        db.delete_runs(ids)
        opened = bundle.unpack(data)
        self.assertEqual(
            (opened["run_id"], opened["runs"], opened["existing"]),
            (self.parent, 3, False),
        )
        self.assertEqual(report.to_csv(self.changed), before)
        self.assertEqual(len(db.get_interviews(self.agents[0]["id"], self.changed)), 1)
        self.assertTrue(
            self.fork_now(self.parent, 2, schedule=[{"cycle": 3, "event": "Boats"}])
        )
        # With part of it still here, a second copy gets new IDs.
        db.delete_runs([self.rerun])
        copy = bundle.unpack(data)
        self.assertNotEqual(copy["run_id"], self.parent)
        self.assertEqual(len(db.descendants(copy["run_id"])), 2)

    def test_damaged_and_hostile_files_change_nothing(self):
        good = json.loads(gzip.decompress(bundle.pack(self.parent)))
        runs = len(db.list_simulation_runs())
        db.delete_runs([self.rerun])
        asked = {"run_id": self.parent, "question": "Stay?", "created_at": "2026"}

        def broken(change):
            body = json.loads(json.dumps(good))
            change(body)
            return gzip.compress(json.dumps(body).encode())

        def unknown_run(body):
            body["tables"]["agent_responses"][0]["run_id"] = "elsewhere"

        def bad_state(body):
            body["tables"]["checkpoints"][1]["state"] = "AAAA"

        def nested(body):
            body["tables"]["exposures"][0]["content"] = {"a": 1}

        def put(value, *path):
            def change(body):
                for step in path[:-1]:
                    body = body[step]
                body[path[-1]] = value

            return change

        changes = [
            put("[", "runs", 0, "schedule"),
            put('[{"event": ""}]', "runs", 0, "schedule"),
            put('["later"]', "runs", 0, "schedule"),
            put('{"step": "eon"}', "runs", 0, "conditions"),
            put("soon", "runs", 0, "year"),
            put(float("inf"), "runs", 0, "temperature"),
            put(10**30, "runs", 0, "seed"),
            put(10**6, "runs", 1, "fork_cycle"),
            put(None, "runs", 0, "event_name"),
            put(None, "runs", 0, "agent_count"),
            put(None, "runs", 1, "fork_cycle"),
            put(good["runs"][1]["run_id"], "runs", 0, "parent_run_id"),
            put(good["runs"][0]["run_id"], "runs", 1, "run_id"),
            put("many", "tables", "agent_responses", 0, "cycle"),
            put(None, "tables", "agent_responses", 0, "agent_id"),
            put([{**asked, "evidence": "[1]"}], "tables", "findings"),
            put([{**asked, "evidence": '{"limit": NaN}'}], "tables", "findings"),
            put([{**asked, "id": "p", "options": "[1, 2]"}], "tables", "polls"),
        ]
        files = [
            b"",
            b"hello",
            gzip.compress(b"[]"),
            gzip.compress(b'{"format":"zell-study"}'),
        ]
        files += [broken(c) for c in (unknown_run, bad_state, nested, *changes)]
        files.append(broken(lambda b: b.update(version=2)))
        for data in files:
            with self.subTest(data[:12]), self.assertRaises(bundle.BundleError):
                bundle.unpack(data)
        self.assertEqual(len(db.list_simulation_runs()), runs - 1)
        # Unknown columns can't reach the SQL statement.
        odd = broken(lambda b: b["runs"][0].update({"x) VALUES (1); --": 1}))
        self.assertFalse(re.search("x\\)", str(bundle.unpack(odd))))

    def test_work_under_way_in_a_file_is_not_waited_for(self):
        body = json.loads(gzip.decompress(bundle.pack(self.parent)))
        body["runs"][0].pop("status")
        body["runs"][1]["status"] = "running"
        poll = {"id": "p", "run_id": self.parent, "question": "Stay?", "cycle": 1}
        poll |= {"options": '["Yes", "No"]', "status": "queued", "created_at": "2026"}
        body["tables"]["polls"] = [poll]
        db.delete_runs([self.parent, *db.descendants(self.parent)])
        bundle.unpack(gzip.compress(json.dumps(body).encode()))
        self.assertEqual(db.get_simulation_run(self.parent)["status"], "interrupted")
        states = {r["status"] for r in db.list_simulation_runs()[-2:]}
        self.assertEqual(states | {db.list_polls()[0]["status"]}, {"interrupted"})
