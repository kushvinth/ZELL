import json
import os
from unittest.mock import patch

import requests

from app.services import llm, search, workbench
from app.simulation import db, executor, orchestrator
from app.simulation.memory import recall, remember
from tests.base import Case, section

FLOOD = "A flood warning is issued for the whole region."


class EngineTests(Case):
    def test_agents_remember_and_word_of_mouth_carries_their_words(self):
        self.people(12, countries=["France"])
        run = self.run_now(
            "",
            3,
            2026,
            schedule=[{"cycle": 1, "event": FLOOD, "audience": {"share": 0.3}}],
            conditions={"news": "off"},
        )
        self.assertEqual(self.status(run), "completed")
        first, later = self.model.prompts[:12], self.model.prompts[12:]
        told = [p for _, p, _ in first if FLOOD in p]
        self.assertTrue(0 < len(told) < 12)
        self.assertFalse(any("WHAT YOU HAVE DONE" in p for _, p, _ in first))
        self.assertTrue(all("WHAT YOU HAVE DONE" in p for _, p, _ in later))
        # Someone told by a friend knows the friend's words, never the official ones.
        kinds = {
            h["via"]
            for h in __import__("app.services.analysis", fromlist=["x"])
            .first_heard(run)[0]
            .values()
        }
        self.assertIn("contact", kinds)
        retold = [
            p
            for _, p, _ in later
            if "said: “A flood is coming.”" in section(p, "YOU ALREADY KNOW")
        ]
        self.assertTrue(retold)
        self.assertFalse(any(FLOOD in p for p in retold))

    def test_a_branch_shares_its_past_and_keeps_its_parents_model(self):
        self.people(6)
        parent = self.run_now(FLOOD, 2, 2026, conditions={"news": "off"})
        self.llm.configure(model="other", temperature=1.5)
        changed, rerun = self.fork_now(
            parent, 1, schedule=[{"cycle": 2, "event": "Rescue boats arrive."}]
        )
        run = db.get_simulation_run(changed)
        self.assertEqual(
            (run["model"], run["temperature"], run["arm"]), ("fake", 0.5, "changed")
        )
        self.assertEqual({p[2]["model"] for p in self.model.prompts}, {"fake"})
        mine, theirs = (
            [(r["agent_id"], r["action"]) for r in db.get_answers(i) if r["cycle"] == 1]
            for i in (changed, parent)
        )
        self.assertEqual(mine, theirs)
        self.assertEqual(
            [r["inherited"] for r in db.get_run_evolution(changed)], [True, False]
        )
        self.assertNotEqual(db.get_simulation_run(rerun)["seed"], run["seed"])
        self.assertEqual(
            workbench.evidence(changed, "errand", None, 3)["responses"], 12
        )

    def test_the_same_seed_repeats_a_run_exactly(self):
        self.people(5)
        runs = [
            self.run_now(FLOOD, 2, 2026, conditions={"news": "off"}) for _ in range(2)
        ]
        a, b = (
            [
                r["action"]
                for r in sorted(
                    db.get_answers(i), key=lambda r: (r["cycle"], r["agent_id"])
                )
            ]
            for i in runs
        )
        self.assertEqual(a, b)

    def test_stop_keeps_finished_cycles_and_resume_continues(self):
        self.people(4)
        run = orchestrator.create_run(FLOOD, 4, 2026, seed=5)
        original = self.engine._cycle

        def stop_in_third(run_row, society, cycle):
            if cycle == 3:
                self.engine._stop.set()
            original(run_row, society, cycle)

        with patch.object(self.engine, "_cycle", stop_in_third):
            self.engine.execute(run)
        self.assertEqual(self.status(run), "stopped")
        self.assertEqual(db.checkpoint_cycles(run), [0, 1, 2])
        self.assertEqual({r["cycle"] for r in db.get_answers(run)}, {1, 2})
        self.engine._stop.clear()
        with patch.object(self.engine, "submit") as submit:
            self.engine.resume(run, 5)
        submit.assert_called_once_with([run])
        self.engine.execute(run)
        self.assertEqual(self.status(run), "completed")
        self.assertEqual(len(db.get_answers(run)), 20)

    def test_an_unreachable_model_fails_the_run_without_inventing_answers(self):
        self.people(4)
        self.model.down = True
        run = self.run_now(FLOOD, 2, 2026)
        row = db.get_simulation_run(run)
        self.assertEqual(row["status"], "failed")
        self.assertIn("Can't reach", row["error"])
        self.assertEqual(db.get_answers(run), [])
        self.model.down = False
        self.engine._stop.clear()
        self.engine.execute(run)
        self.assertEqual(self.status(run), "completed")

    def test_unusable_answers_are_retried_then_left_out(self):
        self.people(6)
        self.llm.configure(concurrency=1)
        self.model.broken = 1
        self.assertEqual(len(db.get_answers(self.run_now(FLOOD, 1, 2026))), 6)
        self.model.broken = 2
        self.assertEqual(len(db.get_answers(self.run_now(FLOOD, 1, 2026))), 5)
        self.model.broken = 99
        run = self.run_now(FLOOD, 1, 2026)
        self.assertIn("usable", db.get_simulation_run(run)["error"])

    def test_requests_that_make_no_sense_are_refused(self):
        with self.assertRaisesRegex(orchestrator.RunError, "Add agents"):
            orchestrator.create_run(FLOOD, 1, 2026)
        self.people(3)
        for bad in (
            {"event": " "},
            {"cycles": 0},
            {"cycles": 10**6},
            {"year": 0},
            {"sample": 9},
            {"conditions": {"rain": 400}},
            {"conditions": {"news": "loud"}},
            {"schedule": [{"cycle": 9, "event": "Late"}]},
        ):
            args = {"event": FLOOD, "cycles": 2, "year": 2026} | bad
            with self.subTest(bad), self.assertRaises(orchestrator.RunError):
                orchestrator.create_run(**args)
        run = self.run_now(FLOOD, 1, 2026)
        with self.assertRaisesRegex(orchestrator.RunError, "Change an event"):
            orchestrator.fork(run, 0, until=1)
        with self.assertRaisesRegex(orchestrator.RunError, "checkpoint"):
            orchestrator.fork(run, 7)

    def test_old_and_unfinished_records_stay_out_of_analysis(self):
        agent = self.people(1)[0]
        run = orchestrator.create_run("Rail strike", 2, 2026)
        legacy = db.create_simulation_run("Old event", 2020, 1, 2)
        for target, raw in ((run, "x"), (legacy, "x"), (legacy, "(fallback)")):
            answer = db.save_agent_response(
                target,
                agent["id"],
                agent["name"],
                agent["role"],
                agent["region"],
                1,
                {"action": "Find shelter", "raw_response": raw},
            )
            db.save_search_entry(target, answer, agent["id"], "Find shelter")
        db.init_db()
        search.reload_index_from_db()
        self.assertEqual(db.get_run_responses(run)["total"], 0)
        self.assertEqual(db.get_run_responses(legacy)["total"], 1)
        self.assertEqual(len(db.get_agent_history(agent["id"])), 1)
        self.assertEqual(len(search.search_responses("shelter", None)[0]), 1)
        with self.assertRaises(orchestrator.RunError):
            orchestrator.fork(
                legacy, 0, until=1, schedule=[{"cycle": 1, "event": "New"}]
            )

    def test_a_restart_marks_runs_interrupted_at_their_last_cycle(self):
        self.people(3)
        run = self.run_now(FLOOD, 1, 2026)
        db.update_run(run, status="running", cycles=3)
        db.save_agent_response(run, "x", "X", "", "", 2, {"action": "half a cycle"})
        self.assertEqual(db.recover_unfinished(), 1)
        self.assertEqual(self.status(run), "interrupted")
        self.assertEqual(db.last_cycles()[run], 1)
        self.assertEqual(len(db._rows("SELECT id FROM agent_responses")), 3)

    def test_memory_keeps_recent_and_important_moments(self):
        mind = {"memory": []}
        for cycle in range(1, 61):
            remember(mind, cycle, f"m{cycle}", 1.0 if cycle == 55 else 0.1)
        kept = recall(mind, 61, limit=3)
        self.assertEqual([c for c, _ in kept], [55, 59, 60])
        self.assertLessEqual(len(mind["memory"]), 40)

    def test_trust_only_moves_in_someone(self):
        self.people(1)
        run = db.get_simulation_run(orchestrator.create_run(FLOOD, 1, 2026))
        (agent,) = orchestrator.load_society(run["run_id"], 0)["agents"].values()
        brief = {"events": [], "known": [], "news": [], "contacts": []}
        reply = dict.fromkeys(executor.REPLY, "x")
        reply |= {"emotion": "calm", "life_now": "the same", "leaving": False}
        for target, trust, change in (
            ("The mayor", "less", "decrease"),
            ("Norwegian Red Cross", "more", "increase"),
            ("The mayor", "the same", "none"),
            ("No particular institution", "less", "none"),
            ("", "more", "none"),
        ):
            answer = reply | {"trust_target": target, "trust": trust}
            with patch.object(self.llm, "generate_json", return_value=answer):
                got = executor.decide(agent, executor.new_mind(), run, 1, brief)
            self.assertEqual(got["trust_change"], change)
            self.assertEqual(got["trust_target"], None if change == "none" else target)
            self.assertEqual(got["is_less_trusting"], change == "decrease")


class ModelTests(Case):
    def test_answers_are_read_around_reasoning_and_checked(self):
        self.assertEqual(
            llm.parse_json('<think>{"a":0}</think> Sure: {"a": 1} ok'), {"a": 1}
        )
        for bad in ("", "no", "[1]", '{"a":'):
            with self.subTest(bad), self.assertRaises(llm.LLMError):
                llm.parse_json(bad)
        with self.assertRaises(llm.LLMError):
            llm._check({"a": "x"}, {"a": {"type": "string", "enum": ["y"]}})
        rule = {"a": {"type": "string", "maxLength": 24}}
        for text, kept in (
            ("Short.", "Short."),
            ("I stay. I will wait and see if", "I stay."),
            ("one two three four five six seven", "one two three four five…"),
        ):
            self.assertEqual(llm._check({"a": text}, rule), {"a": kept})

    def test_a_server_that_cannot_answer_says_why(self):
        def reply(status, body):
            made = requests.Response()
            made.status_code = status
            made._content = body.encode()
            return made

        lost = json.dumps({"error": "Unexpected endpoint (GET /api/tags)"})
        good = json.dumps({"models": [{"name": "fake"}]})
        cases = (
            (requests.ReadTimeout(), "took longer than 5 seconds"),
            (requests.ConnectTimeout(), "Can't reach the model server at test."),
            (reply(200, "<html>Hello</html>"), "test isn't a model server"),
            (reply(200, "[]"), "test isn't a model server"),
            (reply(200, lost), "Unexpected endpoint"),
            (reply(503, "busy"), "refused the request"),
            (reply(200, good), None),
        )
        for provider in ("ollama", "openai"):
            for result, expected in cases:
                service = llm.LLMService(llm.LLMConfig(provider, "http://test", "fake"))
                with (
                    self.subTest(provider=provider, expected=expected),
                    patch.object(requests, "request", side_effect=[result]),
                ):
                    health = service.health_check()
                    if expected:
                        self.assertEqual(health["status"], "unhealthy")
                        self.assertIn(expected, health["detail"])
                    else:
                        self.assertEqual(health["status"], "healthy")
        # The same while people are answering.
        for provider in ("ollama", "openai"):
            service = llm.LLMService(llm.LLMConfig(provider, "http://test", "fake"))
            with (
                patch.object(requests, "request", side_effect=[reply(200, "{}")]),
                self.assertRaisesRegex(llm.LLMError, "empty answer"),
            ):
                service.generate("You are a person.", "Hello?")

    def test_settings_left_empty_fall_back_to_their_defaults(self):
        given = {
            "LLM_PROVIDER": "openai",
            "LLM_BASE_URL": "http://test/v1/",
            "LLM_TIMEOUT": "",
        }
        with patch.dict(os.environ, given):
            config = llm.config_from_env()
        self.assertEqual((config.base_url, config.timeout), ("http://test", 1080))

    def test_saved_settings_survive_a_restart_and_reset(self):
        self.llm.save_settings(temperature=1.2, concurrency=3)
        again = llm.LLMService(llm.LLMConfig("ollama", "http://test", "fake"))
        self.assertEqual((again.config.temperature, again.config.concurrency), (1.2, 3))
        with self.assertRaises(ValueError):
            again.configure(temperature=9)
        self.assertEqual(again.reset_settings().temperature, 0.8)
