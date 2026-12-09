import sqlite3
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import main
from deal_room import create_or_get_deal_room


PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_PATH = PROJECT_ROOT / "app.py"


@pytest.fixture
def profile_link_database(tmp_path, monkeypatch):
    database = tmp_path / "profile-links.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()

    with sqlite3.connect(database) as connection:
        connection.executemany(
            "INSERT INTO users (id, name, email, password_hash, role) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Investor Test", "investor@example.test", "unused", "investor"),
                (2, "Business Test", "business@example.test", "unused", "business"),
                (3, "Unrelated Business", "other@example.test", "unused", "business"),
            ],
        )
        connection.executemany(
            """
            INSERT INTO profiles (
                user_id, sector, funding_amount, business_idea,
                business_solution, investment_interest
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (1, "FinTech", 800_000, "", "", "Payment workflows"),
                (2, "FinTech", 700_000, "", "", ""),
                (3, "HealthTech", 400_000, "", "", ""),
            ],
        )
        connection.execute(
            """
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution, sector,
                funding_required, is_primary
            ) VALUES (2, 'Inventory Bridge', 'Small shops lose track of stock',
                      'A shared inventory platform', 'FinTech', 700000, 1)
            """
        )

    room_id = create_or_get_deal_room(
        database, {"id": 1, "role": "investor"}, 2
    )
    real_connect = sqlite3.connect
    app_database = PROJECT_ROOT / "app.db"

    def connect_to_test_database(path, *args, **kwargs):
        if Path(path) == app_database:
            path = database
        return real_connect(path, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect_to_test_database)
    return room_id


def _run_app(user_id, role, *, room_id, profile_link=False):
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.session_state["user"] = {
        "id": user_id,
        "name": "Test user",
        "email": "test@example.test",
        "role": role,
    }
    if profile_link:
        at.query_params["profile_room_id"] = str(room_id)
    else:
        at.session_state["bridge_section"] = "Deal room"
        at.session_state["deal_room_selection"] = room_id
    at.run()
    assert not at.exception, [item.message for item in at.exception]
    return at


def test_deal_room_link_opens_business_partner_profile(profile_link_database):
    room_id = profile_link_database
    conversation = _run_app(1, "investor", room_id=room_id)

    link = conversation.link_button(key=f"open_conversation_profile_{room_id}")
    assert link.proto.url == f"?profile_room_id={room_id}"
    assert link.value == "🔗"

    profile = _run_app(1, "investor", room_id=room_id, profile_link=True)
    assert profile.session_state["bridge_section"] == "Deal room"
    assert profile.subheader[0].value == "Business Test's profile"
    assert any(element.value == "Business ideas" for element in profile.subheader)
    assert any(
        "A shared inventory platform" in element.value
        for element in profile.markdown
    )


def test_business_partner_profile_shows_investment_interest(profile_link_database):
    room_id = profile_link_database
    profile = _run_app(2, "business", room_id=room_id, profile_link=True)

    assert profile.subheader[0].value == "Investor Test's profile"
    assert any(element.value == "Investment interest" for element in profile.subheader)
    assert any("Payment workflows" in element.value for element in profile.markdown)


def test_profile_link_does_not_show_a_nonparticipant_profile(profile_link_database):
    profile = _run_app(3, "business", room_id=profile_link_database, profile_link=True)

    assert any(
        "This profile is unavailable for your account." in element.value
        for element in profile.error
    )
    assert all(
        "Business Test's profile" != element.value
        for element in profile.subheader
    )
