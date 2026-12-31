"""Who gets created, where places are, what search finds and how personas are written."""

import threading
import time
from collections import Counter
from unittest import TestCase

from app.services import geo, population, search
from app.services.personas import PersonaQueue
from app.simulation import db
from tests.base import Case


class DraftTests(TestCase):
    def test_the_same_seed_gives_the_same_people(self):
        first, again, other = (population.draft(30, seed=s) for s in (4, 4, 5))
        self.assertEqual(first, again)
        self.assertNotEqual([a["name"] for a in first], [a["name"] for a in other])
        self.assertEqual(len({a["id"] for a in first + other}), 60)

    def test_filters_are_respected(self):
        people = population.draft(
            200, seed=1, countries=["Japan", "Peru"], min_age=30, max_age=40
        )
        self.assertEqual({a["country"] for a in people}, {"Japan", "Peru"})
        self.assertTrue(all(30 <= a["age"] <= 40 for a in people))
        nurses = population.draft(5, seed=1, roles=["Nurse"])
        self.assertEqual({a["role"] for a in nurses}, {"Nurse"})
        for bad in ({"countries": ["Narnia"]}, {"min_age": 60, "max_age": 20}):
            with self.subTest(bad), self.assertRaises(ValueError):
                population.draft(5, seed=1, **bad)
        with self.assertRaises(ValueError):
            population.draft(0, seed=1)

    def test_countries_appear_in_proportion_to_their_population(self):
        found = Counter(a["country"] for a in population.draft(4000, seed=2))
        for country in ("India", "China"):  # Each has about 17% of the world.
            self.assertAlmostEqual(found[country] / 4000, 0.17, delta=0.04)
        self.assertGreater(len(found), 60)


class PanelTests(TestCase):
    def test_a_panel_keeps_known_columns_and_describes_the_rest(self):
        agents, problems = population.parse_csv(
            "\ufeffName,Age,Occupation,Country,City,Votes\n"
            "Ada,41,Welder,France,Lyon,left\n"
            "Bo,-3,Cook,France,Paris,right\n"
            "Cy,30,Cook,Atlantis,,\n"
            ",,,,,\n"
            "Di,29.0,Cook,Japan,,\n"
        )
        self.assertEqual([a["name"] for a in agents], ["Ada", "Di"])
        ada = agents[0]
        self.assertEqual(
            (ada["age"], ada["role"], ada["region"]), (41, "Welder", "Lyon")
        )
        self.assertAlmostEqual(ada["lat"], 45.7, delta=0.3)
        self.assertEqual(ada["about"], "Votes: left")
        self.assertEqual(len(problems), 2)
        self.assertIn("Line 3", problems[0])
        with self.assertRaisesRegex(ValueError, "No usable columns"):
            population.parse_csv("a,b\n1,2\n")
        for mark in ";\t":
            agents, _ = population.parse_csv(f"Name{mark}Age\nEve, Dr{mark}52\n")
            self.assertEqual((agents[0]["name"], agents[0]["age"]), ("Eve, Dr", 52))


class PlaceTests(TestCase):
    def test_places_written_by_a_model_are_found(self):
        for text, home, code in (
            ("Lyon, France", None, "FR"),
            ("Paris", "US", "FR"),
            ("my sister's house in Osaka", "JP", "JP"),
            ("Canada", None, "CA"),
            ("the countryside", "FR", None),
            ("", None, None),
        ):
            with self.subTest(text):
                place = geo.find(text, home)
                self.assertEqual(place and place.code, code)


class SearchTests(TestCase):
    def setUp(self):
        self.index = search.TFIDFIndex()
        for i, text in enumerate(
            ("The shuttle bus never came.", "I trust the mayor.", "I bought a bus.")
        ):
            self.index.add_document(str(i), text, {"response_id": i})

    def found(self, query, ids=None):
        return [h["meta"]["response_id"] for h in self.index.search(query, 9, ids)]

    def test_endings_typos_and_filters(self):
        self.assertEqual(self.found("shuttles"), [0])
        self.assertEqual(self.found("mayer"), [1])
        self.assertEqual(self.index.correct("mayer")[1], "mayor")
        self.assertEqual(set(self.found("bus")), {0, 2})
        self.assertEqual(self.found("bus", {2}), [2])
        self.assertEqual(self.found("zeppelin"), [])
        self.assertEqual(self.found("the and of"), [])

    def test_replacing_a_document_forgets_its_old_words(self):
        self.index.add_document("0", "A quiet evening.", {"response_id": 0})
        self.assertEqual(self.found("shuttle"), [])
        self.assertEqual(self.found("evening"), [0])


class PersonaTests(Case):
    def setUp(self):
        super().setUp()
        self.queue = PersonaQueue()

    def finish(self):
        for _ in range(1000):
            if not self.queue.workers:
                return self.queue.stats()
            time.sleep(0.01)
        self.fail("The queue never finished.")

    def test_personas_are_written_and_counted(self):
        agents = self.people(5)
        self.assertEqual(self.queue.enqueue(agents), 5)
        stats = self.finish()
        self.assertEqual((stats["completed"], stats["failed"]), (5, 0))
        self.assertIn("Household", db.get_persona_sections(agents[0]["id"]))
        self.assertEqual({a["persona_status"] for a in db.list_agent_rows()}, {"ready"})

    def test_cancelling_leaves_nobody_half_queued(self):
        agents = self.people(8)
        gate, reply = threading.Event(), self.llm._ollama
        self.llm._ollama = lambda *a: gate.wait(20) and reply(*a)
        self.queue.enqueue(agents)
        while self.queue.stats()["in_progress"] < 2:
            time.sleep(0.01)
        self.assertEqual(self.queue.cancel(), 6)
        # Someone removed while their persona is being written leaves nothing behind.
        busy = [i for i in self.queue.active]
        db.delete_agents(busy[:1])
        gate.set()
        self.finish()
        self.assertEqual(db.get_persona_sections(busy[0]), {})
        statuses = Counter(a["persona_status"] for a in db.list_agent_rows())
        self.assertEqual(statuses, {"none": 6, "ready": 1})

    def test_an_unreachable_model_fails_everyone_once(self):
        self.model.down = True
        self.queue.enqueue(self.people(6))
        stats = self.finish()
        self.assertEqual((stats["failed"], stats["total"]), (6, 6))
        self.assertIn("Can't reach", stats["recently_failed"][0]["error"])
