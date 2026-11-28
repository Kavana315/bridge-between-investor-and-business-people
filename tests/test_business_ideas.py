import sqlite3
import unittest
from unittest.mock import patch

from business_ideas import (
    create_business_idea,
    init_business_ideas_schema,
    list_business_ideas,
    save_primary_business_idea,
)


class BusinessIdeaStorageTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                role TEXT NOT NULL
            );
            CREATE TABLE profiles (
                user_id INTEGER PRIMARY KEY,
                business_idea TEXT,
                business_solution TEXT,
                sector TEXT,
                funding_amount REAL
            );
            INSERT INTO users (id, role) VALUES (1, 'business');
            INSERT INTO profiles VALUES (
                1,
                'Farmers lose crops after harvest',
                'A cold storage service reduces spoilage',
                'AgriTech',
                250000
            );
        """)
        init_business_ideas_schema(self.connection)

    def tearDown(self):
        self.connection.close()

    def test_existing_profile_idea_is_migrated_and_additional_idea_is_separate(self):
        with patch("business_ideas.sqlite3.connect", return_value=self.connection):
            ideas = list_business_ideas(":memory:", 1)
            self.assertEqual(len(ideas), 1)
            self.assertTrue(ideas[0]["is_primary"])

            additional = create_business_idea(":memory:", 1, {
                "title": "Farm equipment marketplace",
                "problem_statement": "Small farms cannot afford seasonal equipment",
                "solution": "A rental marketplace connects farms with local equipment",
                "sector": "AgriTech",
                "funding_required": 100000,
            })
            ideas = list_business_ideas(":memory:", 1)

        self.assertEqual(len(ideas), 2)
        self.assertTrue(ideas[0]["is_primary"])
        self.assertEqual(ideas[1]["id"], additional["id"])
        self.assertFalse(ideas[1]["is_primary"])
        self.assertEqual(ideas[1]["funding_required"], 100000)

    def test_profile_update_updates_only_the_primary_idea(self):
        with patch("business_ideas.sqlite3.connect", return_value=self.connection):
            additional = create_business_idea(":memory:", 1, {
                "title": "Farm equipment marketplace",
                "problem_statement": "Small farms cannot afford seasonal equipment",
                "solution": "A rental marketplace connects farms with local equipment",
                "sector": "AgriTech",
                "funding_required": 100000,
            })
            save_primary_business_idea(self.connection, 1, {
                "business_idea": "Farmers need reliable crop storage",
                "business_solution": "A shared storage network protects produce",
                "sector": "AgriTech",
                "funding_amount": 300000,
            })
            ideas = list_business_ideas(":memory:", 1)

        primary = next(idea for idea in ideas if idea["is_primary"])
        other = next(idea for idea in ideas if not idea["is_primary"])
        self.assertEqual(primary["problem_statement"], "Farmers need reliable crop storage")
        self.assertEqual(primary["funding_required"], 300000)
        self.assertEqual(other["id"], additional["id"])
        self.assertEqual(other["title"], "Farm equipment marketplace")


if __name__ == "__main__":
    unittest.main()
