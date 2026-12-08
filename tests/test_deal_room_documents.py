import io
import sqlite3

from PIL import Image
from fastapi.testclient import TestClient

import main
from deal_room import create_or_get_deal_room


def create_document_test_room(database):
    with sqlite3.connect(database) as connection:
        connection.executemany(
            "INSERT INTO users (id, name, email, password_hash, role) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Investor", "investor@example.test", "unused", "investor"),
                (2, "Business", "business@example.test", "unused", "business"),
                (3, "Other business", "other@example.test", "unused", "business"),
            ],
        )
        connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) VALUES (?, ?, ?)",
            [(1, "SaaS", 500_000), (2, "SaaS", 250_000), (3, "SaaS", 250_000)],
        )
    return create_or_get_deal_room(
        database, {"id": 1, "role": "investor"}, 2
    )


def test_new_conversation_and_messages_are_visible_to_both_participants(
    tmp_path, monkeypatch
):
    database = tmp_path / "shared-deal-room.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()
    with sqlite3.connect(database) as connection:
        connection.executemany(
            "INSERT INTO users (id, name, email, password_hash, role) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (1, "Investor", "investor@example.test", "unused", "investor"),
                (2, "Business", "business@example.test", "unused", "business"),
                (3, "Other business", "other@example.test", "unused", "business"),
            ],
        )
        connection.executemany(
            "INSERT INTO profiles (user_id, sector, funding_amount) VALUES (?, ?, ?)",
            [
                (1, "SaaS", 500_000),
                (2, "SaaS", 250_000),
                (3, "SaaS", 300_000),
            ],
        )

    investor_token = "shared-room-investor-test"
    business_token = "shared-room-business-test"
    main.sessions[investor_token] = {
        "id": 1,
        "role": "investor",
        "name": "Investor",
    }
    main.sessions[business_token] = {
        "id": 2,
        "role": "business",
        "name": "Business",
    }
    investor_headers = {"Authorization": f"Bearer {investor_token}"}
    business_headers = {"Authorization": f"Bearer {business_token}"}

    try:
        with TestClient(main.app) as client:
            assert client.get(
                "/api/deal-room", headers=business_headers
            ).json()["rooms"] == []
            assert client.get(
                "/api/deal-room/contacts", headers=business_headers
            ).json()["contacts"] == []

            opened = client.post(
                "/api/deal-room",
                headers=investor_headers,
                json={"counterpart_id": 2},
            )
            assert opened.status_code == 200
            room_id = opened.json()["room_id"]
            contacts = client.get(
                "/api/deal-room/contacts", headers=investor_headers
            ).json()["contacts"]
            assert [contact["id"] for contact in contacts] == [2]

            sent = client.post(
                f"/api/deal-room/{room_id}/messages",
                headers=investor_headers,
                json={"text": "Hello, I would like to discuss your business."},
            )
            assert sent.status_code == 200

            investor_rooms = client.get(
                "/api/deal-room", headers=investor_headers
            ).json()["rooms"]
            business_rooms = client.get(
                "/api/deal-room", headers=business_headers
            ).json()["rooms"]
            assert investor_rooms[0]["room_id"] == room_id
            assert business_rooms[0]["room_id"] == room_id
            assert business_rooms[0]["counterpart_name"] == "Investor"

            received = client.get(
                f"/api/deal-room/{room_id}/messages",
                headers=business_headers,
            )
            assert received.status_code == 200
            assert received.json()["messages"][0]["text"] == sent.json()["text"]
    finally:
        main.sessions.pop(investor_token, None)
        main.sessions.pop(business_token, None)


def test_deal_room_document_requires_owner_approval_and_is_shared_with_room_only(
    tmp_path, monkeypatch
):
    database = tmp_path / "deal-room-documents.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()
    room_id = create_document_test_room(database)
    tokens = {
        "investor": "document-requester-test",
        "business": "document-owner-test",
        "outsider": "document-outsider-test",
    }
    main.sessions[tokens["investor"]] = {"id": 1, "role": "investor", "name": "Investor"}
    main.sessions[tokens["business"]] = {"id": 2, "role": "business", "name": "Business"}
    main.sessions[tokens["outsider"]] = {"id": 3, "role": "business", "name": "Other"}

    try:
        with TestClient(main.app) as client:
            investor_headers = {"Authorization": f"Bearer {tokens['investor']}"}
            business_headers = {"Authorization": f"Bearer {tokens['business']}"}
            outsider_headers = {"Authorization": f"Bearer {tokens['outsider']}"}

            request = client.post(
                f"/api/deal-room/{room_id}/document-requests",
                headers=investor_headers,
            )
            assert request.status_code == 200
            request_id = request.json()["request_id"]

            pending = client.get(
                f"/api/deal-room/{room_id}/documents",
                headers=business_headers,
            ).json()["requests"]
            assert pending[0]["status"] == "pending"
            assert pending[0]["requester_name"] == "Investor"

            requester_cannot_approve = client.post(
                f"/api/deal-room/{room_id}/document-requests/{request_id}/approve",
                headers=investor_headers,
                files={"file": ("business.txt", b"sample", "text/plain")},
            )
            assert requester_cannot_approve.status_code == 404

            not_shared_before_approval = client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=investor_headers,
            )
            assert not_shared_before_approval.status_code == 404

            document_text = (
                "Synthetic company registration certificate with PAN and GST. "
                "This business agreement contains annual revenue and audited "
                "financial statements for the company and its investors."
            )
            approved = client.post(
                f"/api/deal-room/{room_id}/document-requests/{request_id}/approve",
                headers=business_headers,
                files={"file": ("company-proof.txt", document_text, "text/plain")},
            )
            assert approved.status_code == 200
            assert approved.json()["status"] == "approved"
            assert approved.json()["verified_role"] == "business"

            download = client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=investor_headers,
            )
            assert download.status_code == 200
            assert download.content == document_text.encode()
            assert "company-proof.txt" in download.headers["content-disposition"]

            owner_can_download = client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=business_headers,
            )
            assert owner_can_download.status_code == 200

            outsider_cannot_list_or_download = client.get(
                f"/api/deal-room/{room_id}/documents",
                headers=outsider_headers,
            )
            assert outsider_cannot_list_or_download.status_code == 404
            assert client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=outsider_headers,
            ).status_code == 404
    finally:
        for token in tokens.values():
            main.sessions.pop(token, None)


def test_business_can_request_investor_document_and_owner_can_decline(
    tmp_path, monkeypatch
):
    database = tmp_path / "deal-room-document-decline.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()
    room_id = create_document_test_room(database)
    business_token = "business-document-requester-test"
    investor_token = "investor-document-owner-test"
    main.sessions[business_token] = {"id": 2, "role": "business", "name": "Business"}
    main.sessions[investor_token] = {"id": 1, "role": "investor", "name": "Investor"}

    try:
        with TestClient(main.app) as client:
            request = client.post(
                f"/api/deal-room/{room_id}/document-requests",
                headers={"Authorization": f"Bearer {business_token}"},
            )
            assert request.status_code == 200
            request_id = request.json()["request_id"]

            declined = client.post(
                f"/api/deal-room/{room_id}/document-requests/{request_id}/decline",
                headers={"Authorization": f"Bearer {investor_token}"},
            )
            assert declined.status_code == 200
            assert declined.json()["status"] == "declined"

            requests = client.get(
                f"/api/deal-room/{room_id}/documents",
                headers={"Authorization": f"Bearer {business_token}"},
            ).json()["requests"]
            assert requests[0]["status"] == "declined"
            assert requests[0]["filename"] is None
    finally:
        main.sessions.pop(business_token, None)
        main.sessions.pop(investor_token, None)


def test_business_can_receive_document_shared_by_investor_owner(
    tmp_path, monkeypatch
):
    database = tmp_path / "investor-shared-document.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()
    room_id = create_document_test_room(database)
    business_token = "business-document-receive-test"
    investor_token = "investor-document-share-test"
    main.sessions[business_token] = {"id": 2, "role": "business", "name": "Business"}
    main.sessions[investor_token] = {"id": 1, "role": "investor", "name": "Investor"}

    try:
        with TestClient(main.app) as client:
            business_headers = {"Authorization": f"Bearer {business_token}"}
            investor_headers = {"Authorization": f"Bearer {investor_token}"}
            request = client.post(
                f"/api/deal-room/{room_id}/document-requests",
                headers=business_headers,
            )
            assert request.status_code == 200
            request_id = request.json()["request_id"]

            document_text = (
                "Synthetic investor KYC passport proof of funds bank statement "
                "investment mandate and fund registration for review."
            )
            approved = client.post(
                f"/api/deal-room/{room_id}/document-requests/{request_id}/approve",
                headers=investor_headers,
                files={"file": ("investor-proof.txt", document_text, "text/plain")},
            )
            assert approved.status_code == 200
            assert approved.json()["verified_role"] == "investor"
            assert approved.json()["status"] == "approved"

            download = client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=business_headers,
            )
            assert download.status_code == 200
            assert download.content == document_text.encode()
    finally:
        main.sessions.pop(business_token, None)
        main.sessions.pop(investor_token, None)


def test_requested_image_document_can_be_uploaded_and_shared_in_the_room(
    tmp_path, monkeypatch
):
    database = tmp_path / "investor-shared-image.db"
    monkeypatch.setattr(main, "DATABASE_PATH", database)
    main.init_database()
    room_id = create_document_test_room(database)
    business_token = "business-image-document-receive-test"
    investor_token = "investor-image-document-share-test"
    main.sessions[business_token] = {"id": 2, "role": "business", "name": "Business"}
    main.sessions[investor_token] = {"id": 1, "role": "investor", "name": "Investor"}
    image_buffer = io.BytesIO()
    Image.new("RGB", (1, 1), color="white").save(image_buffer, format="PNG")
    image_content = image_buffer.getvalue()

    try:
        with TestClient(main.app) as client:
            business_headers = {"Authorization": f"Bearer {business_token}"}
            investor_headers = {"Authorization": f"Bearer {investor_token}"}
            request = client.post(
                f"/api/deal-room/{room_id}/document-requests",
                headers=business_headers,
            )
            assert request.status_code == 200
            request_id = request.json()["request_id"]

            approved = client.post(
                f"/api/deal-room/{room_id}/document-requests/{request_id}/approve",
                headers=investor_headers,
                files={"file": ("investor-id.png", image_content, "image/png")},
            )
            assert approved.status_code == 200
            assert approved.json()["filename"] == "investor-id.png"
            assert "not OCR-checked" in approved.json()["notice"]

            download = client.get(
                f"/api/deal-room/{room_id}/documents/{request_id}/download",
                headers=business_headers,
            )
            assert download.status_code == 200
            assert download.headers["content-type"] == "image/png"
            assert download.content == image_content
    finally:
        main.sessions.pop(business_token, None)
        main.sessions.pop(investor_token, None)
