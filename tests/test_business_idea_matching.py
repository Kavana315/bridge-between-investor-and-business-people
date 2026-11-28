import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

import main
from business_ideas import init_business_ideas_schema
from deal_room import init_deal_room_schema


class BusinessIdeaMatchingTests(unittest.TestCase):
    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT,
                role TEXT NOT NULL,
                organization TEXT
            );
            CREATE TABLE profiles (
                user_id INTEGER PRIMARY KEY,
                sector TEXT NOT NULL,
                funding_amount REAL NOT NULL,
                business_idea TEXT DEFAULT '',
                business_solution TEXT DEFAULT '',
                investment_interest TEXT DEFAULT '',
                team_size INTEGER DEFAULT 1,
                founded_year INTEGER
            );
            INSERT INTO users (id, name, role) VALUES
                (1, 'Business', 'business'),
                (2, 'Agriculture Investor', 'investor'),
                (3, 'Software Investor', 'investor');
            INSERT INTO profiles (user_id, sector, funding_amount) VALUES
                (1, 'AgriTech', 100000),
                (2, 'AgriTech', 1000000),
                (3, 'SaaS', 2000000);
        """)
        init_business_ideas_schema(self.connection)
        init_deal_room_schema(self.connection)
        self.connection.executemany("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution, sector,
                funding_required, is_primary
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [
            (
                1,
                "Farm storage",
                "Farmers lose crops after harvest",
                "A cold storage service reduces spoilage",
                "AgriTech",
                100000,
                1,
            ),
            (
                1,
                "Inventory software",
                "Small shops waste money on excess stock",
                "A software platform predicts product demand",
                "SaaS",
                500000,
                0,
            ),
        ])
        self.token = "business-idea-match-test"
        self.investor_token = "investor-idea-match-test"
        self.old_database = main.DATABASE_PATH
        self.old_funded_businesses = main.funded_businesses
        main.DATABASE_PATH = ":memory:"
        main.funded_businesses = pd.DataFrame()
        main.sessions[self.token] = {"id": 1, "role": "business", "name": "Business"}
        main.sessions[self.investor_token] = {
            "id": 3,
            "role": "investor",
            "name": "Software Investor",
        }

    def tearDown(self):
        main.sessions.pop(self.token, None)
        main.sessions.pop(self.investor_token, None)
        main.DATABASE_PATH = self.old_database
        main.funded_businesses = self.old_funded_businesses
        self.connection.close()

    def test_selected_idea_controls_sector_and_funding_for_matches(self):
        with patch("sqlite3.connect", return_value=self.connection):
            ideas = main.get_business_ideas(f"Bearer {self.token}")["business_ideas"]
            selected = next(idea for idea in ideas if idea["title"] == "Inventory software")
            result = main.match(
                main.InvestorMatchRequest(
                    sector="AgriTech",
                    funding_required=100000,
                    idea_id=selected["id"],
                ),
                f"Bearer {self.token}",
            )

        self.assertEqual(result["idea"]["title"], "Inventory software")
        self.assertEqual(result["idea"]["sector"], "SaaS")
        self.assertEqual(result["idea"]["funding_required"], 500000)
        self.assertEqual(
            [match["name"] for match in result["matches"]],
            ["Software Investor"],
        )

    def test_investor_matching_and_assessment_use_separate_saved_ideas(self):
        authorization = f"Bearer {self.investor_token}"
        with patch("sqlite3.connect", return_value=self.connection):
            matches = main.match_businesses(
                authorization,
                sector="SaaS",
                available_funding=1_000_000,
            )
            self.assertEqual(
                [business["id"] for business in matches["matches"]],
                ["idea:2"],
            )
            assessment = main.predict_selected_business(
                main.SelectedBusinessPredictionRequest(
                    business_id="idea:2",
                    sector="SaaS",
                    available_funding=1_000_000,
                ),
                authorization,
            )

        self.assertEqual(assessment["business_id"], "idea:2")
        self.assertEqual(assessment["business_name"], "Business")
        self.assertIn("readiness_score", assessment)


if __name__ == "__main__":
    unittest.main()
