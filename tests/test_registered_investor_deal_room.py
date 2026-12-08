import sqlite3
import unittest
from unittest.mock import patch

import pandas as pd

from business_matching import (
    rank_business_matches,
    rank_investor_matches,
    registered_investor_candidates,
)
from deal_room import (
    create_or_get_deal_room,
    dataset_deal_room_contacts,
    init_deal_room_schema,
    list_deal_contacts,
    list_deal_rooms,
)


class RegisteredInvestorDealRoomTests(unittest.TestCase):
    def test_new_sectors_match_businesses_and_investors(self):
        sector_aliases = {
            "FoodTech": "Food technology",
            "Transportation": "Mobility",
            "Real Estate": "PropTech",
        }

        for sector, candidate_sector in sector_aliases.items():
            with self.subTest(sector=sector, role="business"):
                businesses = pd.DataFrame([{
                    "name": "Registered business",
                    "sector": candidate_sector,
                    "funding_amount": 100_000,
                }])
                matches = rank_business_matches(
                    businesses, sector, available_funding=200_000
                )
                self.assertEqual(len(matches), 1)

            with self.subTest(sector=sector, role="investor"):
                investors = pd.DataFrame([{
                    "name": "Registered investor",
                    "sector": candidate_sector,
                    "focus": "",
                    "all_sectors": "",
                    "min_funding": 0,
                    "max_funding": 200_000,
                }])
                matches = rank_investor_matches(
                    investors, sector, funding_required=100_000
                )
                self.assertEqual(len(matches), 1)

    def test_dataset_profiles_are_reference_only_contacts(self):
        profiles = dataset_deal_room_contacts(
            [{"id": "sample-fund", "name": "Sample Fund", "sector": "AgriTech"}],
            "investor",
        )

        self.assertEqual(profiles[0]["name"], "Sample Fund")
        self.assertEqual(profiles[0]["role"], "investor")
        self.assertEqual(profiles[0]["sector"], "AgriTech")
        self.assertFalse(profiles[0]["contactable"])

    def test_matched_account_opens_room_with_that_investor(self):
        database = ":memory:"
        connection = sqlite3.connect(database)
        try:
            with connection:
                connection.execute("""
                    CREATE TABLE users (
                        id INTEGER PRIMARY KEY,
                        name TEXT NOT NULL,
                        role TEXT NOT NULL,
                        organization TEXT
                    )
                """)
                connection.execute("""
                    CREATE TABLE profiles (
                        user_id INTEGER PRIMARY KEY,
                        sector TEXT NOT NULL,
                        funding_amount REAL NOT NULL
                    )
                """)
                connection.executemany(
                    "INSERT INTO users (id, name, organization, role) VALUES (?, ?, ?, ?)",
                    [
                        (1, "Business", "", "business"),
                        (21, "SaaS Investor", "Investor Co", "investor"),
                        (22, "Health Investor", "", "investor"),
                    ],
                )
                connection.executemany(
                    "INSERT INTO profiles (user_id, sector, funding_amount) VALUES (?, ?, ?)",
                    [
                        (1, "SaaS", 500_000),
                        (21, "SaaS", 1_000_000),
                        (22, "HealthTech", 1_000_000),
                    ],
                )
                init_deal_room_schema(connection)

            business_user = {"id": 1, "role": "business"}
            with patch("deal_room.sqlite3.connect", return_value=connection):
                candidates = registered_investor_candidates(
                    list_deal_contacts(database, business_user)
                )
                matches = rank_investor_matches(candidates, "SaaS", 500_000)
                self.assertEqual(len(matches), 1)
                selected_account_id = int(matches.iloc[0]["account_id"])
                room_id = create_or_get_deal_room(
                    database, business_user, selected_account_id
                )
                rooms = list_deal_rooms(database, business_user["id"])
        finally:
            connection.close()

        self.assertIsNotNone(room_id)
        self.assertEqual(len(rooms), 1)
        self.assertEqual(rooms[0]["counterpart_id"], selected_account_id)


if __name__ == "__main__":
    unittest.main()
