"""The HTTP layer: one study from start to finish, and what bad requests get back."""

import threading
import time
from contextlib import contextmanager

from fastapi.testclient import TestClient

from app.services import talk
from app.simulation import db
from app.simulation.orchestrator import orchestrator
from main import app
from tests.base import Case
from tests.test_engine import FLOOD
from tests.test_study import BOATS


class ApiCase(Case):
    def setUp(self):
        super().setUp()
        self.web = TestClient(app)
        # Background work must not outlive the temporary database.
        self.addCleanup(self.settle)

    def call(self, method, path, expect=200, **options):
        reply = self.web.request(method, path, **options)
        self.assertEqual(reply.status_code, expect, f"{method} {path}: {reply.text}")
        kind = reply.headers.get("content-type", "")
        return reply.json() if kind == "application/json" else reply

    def until(self, done):
        deadline = time.monotonic() + 20
        while not done():
            self.assertLess(time.monotonic(), deadline, "Background work never ended.")
            time.sleep(0.01)

    def settle(self):
        self.until(lambda: not orchestrator._busy)

    def start(self, **options):
        body = {"event": FLOOD, "cycles": 3, "year": 2026, "seed": 5, **options}
        return self.call("POST", "/api/runs", 202, json=body)["run_id"]

    @contextmanager
    def held(self):
        """The model accepts requests but answers none until this ends."""
        gate, reply = threading.Event(), self.llm._ollama

        def wait(*args):
            gate.wait(20)
            return reply(*args)

        self.llm._ollama = wait
        try:
            yield
        finally:
            self.llm._ollama = reply
            gate.set()


class StudyTests(ApiCase):
    def test_one_study_from_people_to_a_shared_file(self):
        options = self.call("GET", "/api/options")
        self.assertIn("France", options["countries"])
        made = self.call(
            "POST",
            "/api/population",
            201,
            json={
                "count": 12,
                "countries": ["France"],
                "seed": 3,
                "write_personas": False,
            },
        )
        self.assertEqual((made["added"], made["seed"]), (12, 3))
        person = made["agents"][0]["id"]

        run = self.start(label="Flood")
        self.settle()
        ids = self.call(
            "POST",
            f"/api/runs/{run}/fork",
            202,
            json={"cycle": 1, "schedule": BOATS, "label": "Boats"},
        )["run_ids"]
        self.settle()
        listed = {r["run_id"]: r for r in self.call("GET", "/api/runs")["runs"]}
        self.assertEqual(set(listed), {run, *ids})
        self.assertEqual({r["last_cycle"] for r in listed.values()}, {3})
        self.assertTrue(all(r["can_branch"] for r in listed.values()))
        self.assertEqual(len(listed[run]["points"]), 3)

        branch = f"/api/runs/{ids[0]}"
        for window in ("last", "all"):
            result = self.call("GET", f"{branch}/compare?window={window}")
            self.assertEqual(len(result["effects"]), 4)
        self.assertEqual(
            len(self.call("GET", f"{branch}/worlds/{person}")["cycles"]), 3
        )
        frames = self.call("GET", f"{branch}/frames")
        self.assertEqual((len(frames["frames"]), frames["twin"]), (3, run))
        self.assertIsNone(self.call("GET", f"/api/runs/{run}/frames")["twin"])
        self.assertEqual(len(self.call("GET", f"{branch}/spread")["events"]), 2)
        self.assertTrue(self.call("GET", f"{branch}/health")["checks"])
        network = self.call("GET", f"{branch}/network")
        self.assertEqual(len(network["agents"]), 12)
        self.assertTrue(network["ties"] and network["talk"])
        story = self.call("GET", f"{branch}/agents/{person}")
        self.assertEqual(
            (
                story["agent"]["id"],
                len(story["steps"]),
                len(story["steps"][0]["heard"]),
            ),
            (person, 3, 1),
        )

        found = self.call("GET", f"{branch}/responses?q=thinkng&per_page=5")
        self.assertEqual((found["corrected"], found["total"]), ("thinking", 36))
        self.assertEqual(len(found["responses"]), 5)
        page = self.call("GET", f"{branch}/responses?cycle=2&leaving=true")
        self.assertTrue(all(r["is_migrating"] for r in page["responses"]))
        self.assertTrue(self.call("GET", "/api/search?q=thinking")["results"])
        answer = self.call(
            "POST",
            "/api/workbench/ask",
            json={"query": "How many leave?", "run_id": ids[0], "interpret": False},
        )
        self.assertEqual(answer["evidence"]["run"]["label"], "Boats")
        # A finding belongs to its study, whichever timeline is open.
        for path in ("/api/workbench", f"/api/workbench?run_id={run}"):
            self.assertEqual(self.call("GET", path)["entries"], [answer])

        types = {
            "pdf": "application/pdf",
            "html": "text/html",
            "md": "text/markdown",
            "tex": "application/x-tex",
            "csv": "text/csv",
            "jsonl": "application/x-ndjson",
        }
        for name, kind in types.items():
            with self.subTest(name):
                file = self.call("GET", f"{branch}/export?format={name}")
                self.assertTrue(file.headers["content-type"].startswith(kind))
                self.assertIn(
                    f'filename="zell-boats-{ids[0][:8]}.{name}"',
                    file.headers["content-disposition"],
                )
                self.assertGreater(len(file.content), 200)
        saved = self.call("GET", f"{branch}/export?format=zell").content
        gone = self.call("DELETE", f"/api/runs/{run}")["deleted"]
        self.assertEqual(set(gone), {run, *ids})
        self.assertEqual(self.call("GET", "/api/runs")["runs"], [])
        opened = self.call(
            "POST",
            "/api/studies",
            201,
            content=saved,
            headers={"Content-Type": "application/gzip"},
        )
        self.assertEqual((opened["run_id"], opened["runs"]), (run, 3))
        self.assertEqual(
            len(self.call("GET", f"{branch}/compare")["effects"]),
            4,
        )
        (kept,) = self.call("GET", "/api/workbench")["entries"]
        self.assertEqual(
            (kept["question"], kept["evidence"]),
            (answer["question"], answer["evidence"]),
        )

    def test_comparing_options_and_repeating_one(self):
        self.people(8)
        run = self.start(label="Flood")
        self.settle()
        made = []
        for event in ("Boats arrive.", "The bridge closes."):
            plan = {"cycle": 1, "schedule": [{"cycle": 2, "event": event}]}
            made += self.call("POST", f"/api/runs/{run}/fork", 202, json=plan)[
                "run_ids"
            ]
        self.settle()
        boats, rerun, bridge = made  # Both options share one unchanged rerun.
        found = self.call("GET", f"/api/runs/{run}/options")["options"]
        self.assertEqual([len(o["effects"]) for o in found], [4, 4])
        rival = f"/api/runs/{run}/options?window=all&against={boats}"
        left = self.call("GET", rival)["options"]
        self.assertEqual([o["run_id"] for o in left], [bridge])
        self.call("GET", f"/api/runs/{run}/options?against=nothing", 404)

        branch = f"/api/runs/{bridge}"
        self.call("POST", f"{branch}/repeat", 422, json={"people": 1})
        self.call("POST", "/api/runs/nothing/repeat", 404, json={"people": 9})
        ask = {"people": 9, "seed": 1}
        made = self.call("POST", f"{branch}/repeat", 202, json=ask)["run_ids"]
        self.settle()
        for one in (bridge, made[1]):
            both = self.call("GET", f"/api/runs/{one}/repeats?window=all")
            self.assertEqual([s["people"] for s in both["studies"]], [8, 9])
            self.assertEqual(both["together"]["people"], 17)

        # Unchanged reruns go by the name of the run they repeat.
        self.call("PATCH", f"/api/runs/{run}", json={"label": "Storm"})
        names = {r["run_id"]: r["label"] for r in self.call("GET", "/api/runs")["runs"]}
        self.assertEqual((names[run], names[rerun]), ("Storm", "Storm"))
        self.assertNotEqual(names[bridge], "Storm")

    def test_talking_to_agents(self):
        person = self.people(8)[0]["id"]
        run = self.start(cycles=1)
        self.settle()
        body = {"question": "How are you?", "run_id": run}
        answer = self.call("POST", f"/api/agents/{person}/interview", json=body)
        self.assertEqual((answer["cycle"], answer["run_id"]), (1, run))
        path = f"/api/agents/{person}/interviews"
        self.assertEqual(len(self.call("GET", f"{path}?run_id={run}")["interviews"]), 1)
        poll = self.call(
            "POST",
            "/api/polls",
            202,
            json={"question": "Stay?", "options": ["Yes", "No"], "run_id": run},
        )["id"]
        self.until(
            lambda: (
                self.call("GET", f"/api/polls/{poll}")["status"]
                not in ("queued", "running")
            )
        )
        result = self.call("GET", f"/api/polls/{poll}")
        self.assertEqual((result["status"], result["answered"]), ("completed", 8))

        other = self.call("GET", "/api/agents")["agents"][1]["id"]
        self.call("POST", f"/api/agents/{other}/interview", json=body)
        self.call(
            "POST",
            "/api/workbench/ask",
            json={"query": "Who?", "run_id": run, "interpret": False},
        )
        found = self.call("GET", f"/api/workbench?run_id={run}")["entries"]
        self.assertEqual({e["kind"] for e in found}, {"ask", "interview", "poll"})
        talk = next(e for e in found if e["kind"] == "interview")
        self.assertEqual([a["agent_id"] for a in talk["answers"]], [person, other])
        for name in ("pdf", "html", "md", "tex", "json"):
            with self.subTest(name):
                file = self.web.get(f"/api/workbench/export?format={name}")
                self.assertEqual(file.status_code, 200)
                if name != "pdf":
                    for entry in found:
                        self.assertIn(entry["question"], file.text)
        file = self.web.get(f"/api/workbench/export?format=md&key={talk['key']}")
        self.assertIn("zell-how-are-you.md", file.headers["content-disposition"])
        self.assertNotIn("Stay?", file.text)
        for entry in found:
            self.call("DELETE", f"/api/workbench/{entry['key']}")
        self.call("DELETE", f"/api/workbench/{talk['key']}", 404)
        self.call("GET", "/api/workbench/export?format=md", 404)
        self.assertEqual(self.call("GET", "/api/workbench")["entries"], [])
        self.assertEqual(self.call("GET", "/api/polls")["polls"], [])
        self.call("GET", f"/api/polls/{poll}", 404)
        self.assertEqual(
            len(self.call("POST", "/api/suggest", json={"run_id": run})["ideas"]), 2
        )

    def test_deleting_a_study_ends_its_polls(self):
        self.people(8)
        run = self.start(cycles=1)
        self.settle()
        asked = len(self.model.prompts)
        poll = {"question": "Stay?", "options": ["Yes", "No"], "run_id": run}
        with self.held():
            started = self.call("POST", "/api/polls", 202, json=poll)["id"]
            self.until(
                lambda: self.call("GET", f"/api/polls/{started}")["status"] == "running"
            )
            self.call("DELETE", f"/api/runs/{run}")
        talk.pollster._pool.submit(lambda: None).result(20)
        # Only the two questions already under way were answered.
        self.assertLessEqual(len(self.model.prompts) - asked, 2)
        self.assertEqual(db.get_poll_answers(started), [])

    def test_a_question_to_both_timelines_is_one_entry(self):
        person = self.people(5)[0]
        run = self.start(cycles=2)
        self.settle()
        change = {"cycle": 1, "conditions": {"news": "alarming"}, "reruns": 0}
        (branch,) = self.call("POST", f"/api/runs/{run}/fork", 202, json=change)[
            "run_ids"
        ]
        apart = self.start(cycles=2)
        self.settle()
        question = {"question": "What now?", "cycle": 2}
        poll = {"question": "Stay?", "options": ["Yes", "No"], "cycle": 2}
        for one in (branch, run, apart):
            self.call(
                "POST",
                f"/api/agents/{person['id']}/interview",
                json={**question, "run_id": one},
            )
            self.call("POST", "/api/polls", 202, json={**poll, "run_id": one})
        self.until(
            lambda: all(
                p["status"] == "completed"
                for p in self.call("GET", "/api/polls")["polls"]
            )
        )
        listed = {r["run_id"]: r for r in self.call("GET", "/api/runs")["runs"]}
        self.assertEqual([p["cycle"] for p in listed[branch]["points"]], [1, 2])
        self.assertEqual(listed[branch]["points"][0], listed[run]["points"][0])
        found = self.call("GET", f"/api/workbench?run_id={branch}")["entries"]
        self.assertEqual(len(found), 2)
        for entry in found:
            asked = entry.get("answers") or entry["polls"]
            self.assertEqual({a["run_id"] for a in asked}, {branch, run})
        self.assertEqual(len(self.call("GET", "/api/workbench")["entries"]), 4)
        text = self.web.get(f"/api/workbench/export?format=md&run_id={run}").text
        self.assertIn("With the change", text)
        self.call("GET", "/api/workbench?run_id=nothing", 404)

    def test_a_run_can_be_stopped_resumed_and_annotated(self):
        self.people(3)
        with self.held():
            run = self.start()
            waiting = self.start(label="Second")
            self.until(lambda: self.call("GET", "/api/runs/status")["is_running"])
            status = self.call("GET", "/api/runs/status")
            self.assertEqual((status["run_id"], status["queue"]), (run, [waiting]))
            self.call("DELETE", f"/api/runs/{run}", 409)
            self.call("POST", f"/api/runs/{run}/resume", 400, json={})
            for one in (waiting, run):
                self.call("POST", f"/api/runs/{one}/stop", 202)
            self.assertTrue(self.call("GET", "/api/runs/status")["stopping"])
        self.settle()
        self.assertEqual((self.status(run), self.status(waiting)), ("stopped",) * 2)
        self.call("POST", f"/api/runs/{run}/stop", 409)
        self.call("POST", f"/api/runs/{run}/resume", 202, json={"cycles": 2})
        self.settle()
        after = self.call("GET", f"/api/runs/{run}")
        self.assertEqual(
            (after["status"], after["checkpoints"]), ("completed", [0, 1, 2])
        )
        self.assertEqual(len(after["cycles_recorded"]), 2)
        changes = {"label": " Spring flood ", "notes": "Odd trust.", "pinned": True}
        edited = self.call("PATCH", f"/api/runs/{run}", json=changes)
        self.assertEqual((edited["label"], edited["pinned"]), ("Spring flood", True))
        edited = self.call("PATCH", f"/api/runs/{run}", json={"label": ""})
        self.assertEqual((edited["label"], edited["notes"]), (None, "Odd trust."))


class PeopleTests(ApiCase):
    def test_adding_reading_and_removing_people(self):
        panel = "name,age,country,Smokes\nAda,40,France,yes\nBo,old,France,no\n"
        added = self.call("POST", "/api/population/import", 201, json={"csv": panel})
        self.assertEqual((added["added"], added["skipped"]), (1, 1))
        ada = added["agents"][0]["id"]
        self.assertIn(
            "Smokes: yes", str(self.call("GET", f"/api/agents/{ada}")["persona"])
        )
        written = self.call("POST", f"/api/agents/{ada}/persona")
        self.assertIn("Background", written)
        wish = self.call(
            "POST", "/api/population/describe", json={"text": "older nurses in Japan"}
        )
        self.assertEqual(wish["roles"], ["Nurse"])
        self.people(2)
        self.assertEqual(self.call("GET", "/api/agents")["count"], 3)
        remove = {"ids": [ada]}
        self.assertEqual(
            self.call("POST", "/api/agents/delete", json=remove), {"deleted": 1}
        )
        self.call("GET", f"/api/agents/{ada}", 404)
        self.call("POST", "/api/agents/delete", json={"ids": None})
        self.assertEqual(self.call("GET", "/api/agents")["agents"], [])


class ModelTests(ApiCase):
    def test_settings_and_model_checks(self):
        settings = self.call("GET", "/api/settings")
        self.assertEqual((settings["model"], settings["has_key"]), ("fake", False))
        self.assertNotIn("api_key", str(settings))
        changed = self.call(
            "PATCH", "/api/settings", json={"model": "other", "temperature": 0.2}
        )
        self.assertEqual((changed["model"], changed["temperature"]), ("other", 0.2))
        for bad in ({"model": "missing"}, {"temperature": 9}, {"concurrency": 0}):
            with self.subTest(bad):
                self.call("PATCH", "/api/settings", 400, json=bad)
        self.assertEqual(self.call("DELETE", "/api/settings")["model"], "fake")
        self.assertEqual(self.call("GET", "/api/llm/models")["current_model"], "fake")
        self.assertIn("stay", self.call("POST", "/api/llm/test")["reply"])
        self.call("POST", "/api/llm/pull", 422, json={"model": "a b; rm"})
        self.model.down = True
        self.assertIn("Can't reach", self.call("POST", "/api/llm/test", 503)["detail"])


class ErrorTests(ApiCase):
    def test_bad_requests_explain_themselves(self):
        start = {"event": FLOOD, "cycles": 1, "year": 2026}
        self.call("POST", "/api/runs", 400, json=start)  # Nobody to simulate yet.
        person = self.people(3)[0]["id"]
        run = self.start(cycles=1)
        self.settle()
        nowhere = "/api/runs/nowhere"
        gzip = {"Content-Type": "application/gzip"}
        for method, path, status, options in (
            ("GET", nowhere, 404, {}),
            ("GET", f"{nowhere}/export?format=pdf", 404, {}),
            ("GET", f"{nowhere}/responses", 404, {}),
            ("GET", f"/api/runs/{run}/export?format=exe", 422, {}),
            ("GET", f"/api/runs/{run}/compare", 400, {}),
            ("GET", f"/api/runs/{run}/worlds/{person}", 400, {}),
            ("POST", "/api/runs", 422, {"json": {**start, "cycles": 0}}),
            ("POST", "/api/runs", 400, {"json": {**start, "event": "  "}}),
            ("POST", "/api/runs", 400, {"json": {**start, "sample": 99}}),
            ("POST", f"/api/runs/{run}/fork", 400, {"json": {"cycle": 7}}),
            ("POST", f"/api/runs/{run}/fork", 400, {"json": {"cycle": 0}}),
            ("POST", "/api/agents/nobody/interview", 404, {"json": {"question": "?"}}),
            (
                "POST",
                "/api/population",
                400,
                {"json": {"count": 1, "countries": ["X"]}},
            ),
            ("POST", "/api/studies", 415, {"content": b"x"}),
            ("POST", "/api/studies", 400, {"content": b"x", "headers": gzip}),
            (
                "POST",
                "/api/workbench/ask",
                404,
                {"json": {"query": "Who?", "run_id": "nowhere"}},
            ),
            ("GET", "/api/polls/nowhere", 404, {}),
        ):
            with self.subTest(f"{method} {path} {options}"):
                self.assertTrue(self.call(method, path, status, **options)["detail"])

    def test_only_local_pages_may_call_the_api(self):
        for origin, allowed in (
            ("http://localhost:5173", True),
            ("http://127.0.0.1:3000", True),
            ("https://evil.example", False),
            ("http://localhost.evil.example", False),
        ):
            with self.subTest(origin):
                reply = self.web.get("/health", headers={"Origin": origin})
                self.assertEqual(
                    "access-control-allow-origin" in reply.headers, allowed
                )
