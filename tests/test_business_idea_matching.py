import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

import main
from business_ideas import init_business_ideas_schema
from deal_room import (
    create_or_get_deal_room,
    init_deal_room_schema,
    list_deal_rooms,
)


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
                (3, 'Software Investor', 'investor'),
                (4, 'Profile Only Business', 'business');
            INSERT INTO profiles (user_id, sector, funding_amount) VALUES
                (1, 'AgriTech', 100000),
                (2, 'AgriTech', 1000000),
                (3, 'SaaS', 2000000),
                (4, 'SaaS', 300000);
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

    def test_business_profile_preferences_control_investor_matches(self):
        with patch("sqlite3.connect", return_value=self.connection):
            ideas = main.get_business_ideas(f"Bearer {self.token}")["business_ideas"]
            selected = next(idea for idea in ideas if idea["title"] == "Inventory software")
            result = main.match(
                main.InvestorMatchRequest.model_validate({
                    "sector": "SaaS",
                    "funding_required": 500000,
                    "idea_id": selected["id"],
                }),
                f"Bearer {self.token}",
            )

        self.assertEqual(result["preferences"]["sector"], "AgriTech")
        self.assertEqual(result["preferences"]["funding_required"], 100000)
        self.assertEqual(result["idea"]["title"], "Inventory software")
        self.assertEqual(
            [match["name"] for match in result["matches"]],
            ["Agriculture Investor"],
        )

    def test_investor_matches_use_business_profile_but_keep_each_idea_selectable(self):
        self.connection.execute(
            "INSERT INTO users (id, name, role) VALUES (10, 'SaaS Business', 'business')"
        )
        self.connection.execute("""
            INSERT INTO profiles (user_id, sector, funding_amount)
            VALUES (10, 'SaaS', 500000)
        """)
        self.connection.executemany("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution, sector,
                funding_required, is_primary
            )
            VALUES (10, ?, ?, ?, ?, ?, ?)
        """, [
            (
                "Primary profile idea",
                "Primary problem",
                "Primary solution",
                "SaaS",
                100000,
                1,
            ),
            (
                "Additional idea",
                "Additional problem",
                "Additional solution",
                "HealthTech",
                900000,
                0,
            ),
        ])

        with patch("sqlite3.connect", return_value=self.connection):
            matches = main.match_businesses(f"Bearer {self.investor_token}")["matches"]

        selected_business_ideas = [
            match for match in matches if match["business_account_id"] == 10
        ]
        self.assertEqual(len(selected_business_ideas), 2)
        self.assertEqual(
            {match["sector"] for match in selected_business_ideas},
            {"SaaS"},
        )
        self.assertEqual(
            {match["business_idea"] for match in selected_business_ideas},
            {"Primary problem", "Additional problem"},
        )
        self.assertEqual(
            {match["business_solution"] for match in selected_business_ideas},
            {"Primary solution", "Additional solution"},
        )

    def test_investor_matching_and_assessment_use_separate_saved_ideas(self):
        authorization = f"Bearer {self.investor_token}"
        self.connection.execute(
            "INSERT INTO users (id, name, role) VALUES (10, 'Profile Matched Business', 'business')"
        )
        self.connection.execute("""
            INSERT INTO profiles (
                user_id, sector, funding_amount, business_idea, business_solution
            ) VALUES (10, 'SaaS', 500000, 'Business-profile problem', 'Business-profile solution')
        """)
        with patch("sqlite3.connect", return_value=self.connection):
            matches = main.match_businesses(authorization)
            self.assertEqual(
                [business["id"] for business in matches["matches"]],
                ["profile:10", "profile:4"],
            )
            with self.assertRaises(main.HTTPException) as context:
                main.predict_selected_business(
                    main.SelectedBusinessPredictionRequest(
                        business_id="profile:4",
                    ),
                    authorization,
                )
            self.assertEqual(context.exception.status_code, 422)
            assessment = main.predict_selected_business(
                main.SelectedBusinessPredictionRequest(
                    business_id="profile:10",
                ),
                authorization,
            )

        self.assertEqual(assessment["business_id"], "profile:10")
        self.assertEqual(assessment["business_name"], "Profile Matched Business")
        self.assertIn("readiness_score", assessment)

    def test_business_matching_returns_all_registered_investors_matching_preferences(self):
        extra_investors = [
            (account_id, f"AgriTech Investor {account_id}", "investor")
            for account_id in range(10, 17)
        ]
        self.connection.executemany(
            "INSERT INTO users (id, name, role) VALUES (?, ?, ?)",
            extra_investors,
        )
        self.connection.executemany(
            "INSERT INTO users (id, name, role) VALUES (?, ?, 'investor')",
            [
                (17, "Underfunded AgriTech Investor"),
                (18, "Other Sector Investor"),
            ],
        )
        self.connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) "
            "VALUES (?, 'AgriTech', 750000)",
            [(account_id,) for account_id in range(10, 17)],
        )
        self.connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) VALUES (?, ?, ?)",
            [(17, "AgriTech", 50000), (18, "SaaS", 1_000_000)],
        )

        with patch("sqlite3.connect", return_value=self.connection):
            result = main.match(
                main.InvestorMatchRequest.model_validate({
                    "sector": "SaaS",
                    "funding_required": 500000,
                }),
                f"Bearer {self.token}",
            )

        self.assertEqual(len(result["matches"]), 9)
        self.assertEqual(
            {match["account_id"] for match in result["matches"]},
            {2, *range(10, 18)},
        )

    def test_investor_matching_returns_all_registered_businesses_matching_preferences(self):
        extra_businesses = [
            (account_id, f"SaaS Business {account_id}", "business")
            for account_id in range(10, 21)
        ]
        self.connection.executemany(
            "INSERT INTO users (id, name, role) VALUES (?, ?, ?)",
            extra_businesses,
        )
        self.connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) "
            "VALUES (?, 'SaaS', 100000)",
            [(account_id,) for account_id in range(10, 21)],
        )
        self.connection.executemany(
            "INSERT INTO users (id, name, role) VALUES (?, ?, 'business')",
            [
                (21, "Over Budget Business"),
                (22, "Other Sector Business"),
            ],
        )
        self.connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) VALUES (?, ?, ?)",
            [(21, "SaaS", 2_000_001), (22, "HealthTech", 100_000)],
        )
        self.connection.executemany("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution, sector,
                funding_required
            )
            VALUES (?, ?, 'A software problem statement', 'A software solution', 'SaaS', 100000)
        """, [
            (account_id, f"SaaS Idea {account_id}")
            for account_id in range(10, 21)
        ])

        with patch("sqlite3.connect", return_value=self.connection):
            result = main.match_businesses(f"Bearer {self.investor_token}")

        self.assertEqual(len(result["matches"]), 13)
        self.assertEqual(result["available_funding"], 2_000_000)
        self.assertEqual(
            {business["business_account_id"] for business in result["matches"]},
            {4, *range(10, 22)},
        )

    def test_business_matching_returns_only_registered_profile_matches(self):
        main.funded_businesses = pd.DataFrame([
            {
                "id": f"dataset:{index}",
                "name": f"Dataset business {index}",
                "sector": "SaaS",
                "funding_amount": 100000,
                "business_idea": "A software platform",
                "business_solution": "",
                "source": "Historical dataset",
                "funding_type": "Funding requested",
                "location": "",
                "stage": "",
            }
            for index in range(12)
        ])
        with patch("sqlite3.connect", return_value=self.connection):
            result = main.match_businesses(f"Bearer {self.investor_token}")

        self.assertEqual(
            {business["id"] for business in result["matches"]},
            {"profile:4"},
        )
        self.assertNotIn("historical_matches", result)
        with patch("sqlite3.connect", return_value=self.connection):
            with self.assertRaises(main.HTTPException) as context:
                main.predict_selected_business(
                    main.SelectedBusinessPredictionRequest(
                        business_id="dataset:0",
                    ),
                    f"Bearer {self.investor_token}",
                )
        self.assertEqual(context.exception.status_code, 404)

    def test_registered_business_preferences_come_from_profile_not_saved_idea(self):
        self.connection.execute(
            "INSERT INTO users (id, name, role) VALUES (10, 'Agri Profile Business', 'business')"
        )
        self.connection.execute("""
            INSERT INTO profiles (user_id, sector, funding_amount)
            VALUES (10, 'AgriTech', 150000)
        """)
        self.connection.execute("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution, sector,
                funding_required, is_primary
            ) VALUES (10, 'SaaS Additional Idea', 'Problem', 'Solution', 'SaaS', 900000, 0)
        """)

        with patch("sqlite3.connect", return_value=self.connection):
            result = main.match_businesses(f"Bearer {self.investor_token}")

        matched = next(
            (
                business for business in result["matches"]
                if business["business_account_id"] == 10
            ),
            None,
        )
        self.assertIsNone(matched)

    def test_investor_can_open_conversation_with_selected_business_account(self):
        investor = {"id": 3, "role": "investor"}
        with patch("sqlite3.connect", return_value=self.connection):
            room_id = create_or_get_deal_room(
                main.DATABASE_PATH, investor, counterpart_id=4
            )
            rooms = list_deal_rooms(main.DATABASE_PATH, investor["id"])

        self.assertIsNotNone(room_id)
        self.assertEqual(len(rooms), 1)
        self.assertEqual(rooms[0]["counterpart_id"], 4)
        self.assertEqual(rooms[0]["counterpart_name"], "Profile Only Business")


if __name__ == "__main__":
    unittest.main()
