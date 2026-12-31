"""A temporary database and a stand-in for the model server."""

import json
import random
import re
from pathlib import Path
from string import ascii_lowercase
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.services import llm, population, search
from app.simulation import db
from app.simulation.orchestrator import Orchestrator, create_run, fork


class FakeModel:
    """Answers from the prompt and seed alone, so equal input gives equal output.

    Agents who know about a flood tend to leave. Agents who know about boats stay.
    """

    def __init__(self):
        self.prompts = []
        self.down = False
        self.broken = 0

    def __call__(self, messages, options, schema):
        if self.down:
            raise llm.LLMUnavailable("Can't reach the model server at test.")
        prompt = messages[-1]["content"]
        self.prompts.append((messages[0]["content"], prompt, options))
        if self.broken:
            self.broken -= 1
            return "not json", 1
        rng = random.Random(f"{options['seed']}|{messages[0]['content']}|{prompt}")

        def words():
            return " ".join(
                "".join(rng.choices(ascii_lowercase, k=6)) for _ in range(3)
            )

        fields = (schema or {}).get("properties", {})
        if "action" in fields:
            boats, flood = "boats" in prompt.lower(), "flood" in prompt.lower()
            leaving = rng.random() < (0.1 if boats else 0.8 if flood else 0.05)
            reply = {
                "thoughts": f"I keep thinking about {words()}.",
                "emotion": rng.choice(["afraid", "worried", "calm"]),
                "life_now": rng.choice(["worse", "the same", "better"]),
                "action": f"I go out for {words()}.",
                "plan": "I will wait.",
                "leaving": leaving,
                "destination": "Lyon, France" if leaving else "",
                "move_reason": "The water is rising too fast.",
                "trust_target": "the city",
                "trust_reason": "They were slow.",
                "trust": "less" if flood and rng.random() < 0.5 else "the same",
                "said": "They are sending boats!"
                if boats
                else "A flood is coming."
                if flood
                else "Hello.",
            }
        elif "choice" in fields:
            reply = {"reason": "Because.", "choice": fields["choice"]["enum"][0]}
        elif "ideas" in fields:
            reply = {"ideas": ["The bridge closes.", " ", "Fuel is rationed."]}
        elif "countries" in fields:
            reply = {
                "count": 12,
                "countries": ["Japan", "Narnia"],
                "roles": ["Nurse"],
                "min_age": 70,
                "max_age": 30,
            }
        elif "Background" in fields:
            reply = {name: f"{name} text." for name in fields}
        else:
            return "I would rather stay here.", 6
        return json.dumps(reply), 40


class Case(TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(folder) / "test.db"))
        self.enterContext(patch.object(search, "_global_index", search.TFIDFIndex()))
        db.init_db()
        service = llm.LLMService(
            llm.LLMConfig(
                "ollama", "http://test", "fake", temperature=0.5, concurrency=2
            )
        )
        self.model = service._ollama = FakeModel()
        service.list_models = lambda: [{"name": "fake"}, {"name": "other"}]
        self.llm = self.enterContext(patch.object(llm, "_service", service))
        self.engine = Orchestrator()

    def people(self, count, **options):
        return population.add(population.draft(count, seed=7, **options))

    def run_now(self, *args, **options):
        """Create a run and finish it before returning."""
        run_id = create_run(*args, **{"seed": 5, **options})
        self.engine.execute(run_id)
        return run_id

    def fork_now(self, *args, **options):
        ids = fork(*args, **options)
        for run_id in ids:
            self.engine.execute(run_id)
        return ids

    def status(self, run_id):
        return db.get_simulation_run(run_id)["status"]


def section(prompt, title):
    """One headed list from a prompt."""
    found = re.search(rf"{title}[^\n]*\n((?:- .*\n?)+)", prompt)
    return found[1] if found else ""
