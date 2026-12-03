import sqlite3
import json


def init_deal_room_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS deal_rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            investor_id INTEGER NOT NULL,
            business_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (investor_id, business_id),
            FOREIGN KEY (investor_id) REFERENCES users(id),
            FOREIGN KEY (business_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS deal_room_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            sender_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (room_id) REFERENCES deal_rooms(id),
            FOREIGN KEY (sender_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS deal_room_document_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_id INTEGER NOT NULL,
            requester_id INTEGER NOT NULL,
            owner_id INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'declined')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (room_id) REFERENCES deal_rooms(id),
            FOREIGN KEY (requester_id) REFERENCES users(id),
            FOREIGN KEY (owner_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_document_request_per_pair
        ON deal_room_document_requests (room_id, requester_id, owner_id)
        WHERE status = 'pending'
    """)
    connection.execute("""
        CREATE TABLE IF NOT EXISTS deal_room_shared_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL UNIQUE,
            filename TEXT NOT NULL,
            content_type TEXT NOT NULL,
            content BLOB NOT NULL,
            trust_score INTEGER NOT NULL,
            risk_level TEXT NOT NULL,
            checks_json TEXT NOT NULL,
            notice TEXT NOT NULL,
            shared_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (request_id) REFERENCES deal_room_document_requests(id)
        )
    """)


def create_deal_room_document_request(database, room_id, requester_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        room = connection.execute("""
            SELECT investor_id, business_id FROM deal_rooms
            WHERE id = ? AND (investor_id = ? OR business_id = ?)
        """, (room_id, requester_id, requester_id)).fetchone()
        if room is None:
            return None

        owner_id = (
            room["business_id"]
            if requester_id == room["investor_id"]
            else room["investor_id"]
        )
        pending = connection.execute("""
            SELECT id FROM deal_room_document_requests
            WHERE room_id = ? AND requester_id = ? AND owner_id = ?
              AND status = 'pending'
        """, (room_id, requester_id, owner_id)).fetchone()
        if pending is not None:
            return int(pending["id"])

        cursor = connection.execute("""
            INSERT INTO deal_room_document_requests
                (room_id, requester_id, owner_id)
            VALUES (?, ?, ?)
        """, (room_id, requester_id, owner_id))
        return int(cursor.lastrowid)


def list_deal_room_document_requests(database, room_id, user_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        room = connection.execute("""
            SELECT id FROM deal_rooms
            WHERE id = ? AND (investor_id = ? OR business_id = ?)
        """, (room_id, user_id, user_id)).fetchone()
        if room is None:
            return None
        rows = connection.execute("""
            SELECT r.id AS request_id, r.room_id, r.requester_id, r.owner_id,
                   r.status, r.created_at, r.updated_at,
                   requester.name AS requester_name,
                   requester.role AS requester_role,
                   owner.name AS owner_name,
                   owner.role AS owner_role,
                   d.filename, d.content_type, d.trust_score, d.risk_level,
                   d.checks_json, d.notice, d.shared_at
            FROM deal_room_document_requests r
            JOIN users requester ON requester.id = r.requester_id
            JOIN users owner ON owner.id = r.owner_id
            LEFT JOIN deal_room_shared_documents d ON d.request_id = r.id
            WHERE r.room_id = ?
            ORDER BY r.id DESC
        """, (room_id,)).fetchall()
    requests = []
    for row in rows:
        request = dict(row)
        request["checks"] = json.loads(request.pop("checks_json")) if request["checks_json"] else None
        requests.append(request)
    return requests


def respond_to_deal_room_document_request(
    database,
    room_id,
    request_id,
    owner_id,
    decision,
    document=None,
):
    if decision not in {"approve", "decline"}:
        raise ValueError("Choose approve or decline")
    if decision == "approve" and not document:
        raise ValueError("Choose a document to share")

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")
        request = connection.execute("""
            SELECT id FROM deal_room_document_requests
            WHERE id = ? AND room_id = ? AND owner_id = ? AND status = 'pending'
        """, (request_id, room_id, owner_id)).fetchone()
        if request is None:
            return None

        if decision == "approve":
            verification = document["verification"]
            connection.execute("""
                INSERT INTO deal_room_shared_documents (
                    request_id, filename, content_type, content, trust_score,
                    risk_level, checks_json, notice
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request_id,
                document["filename"],
                document["content_type"],
                document["content"],
                verification["trust_score"],
                verification["risk_level"],
                json.dumps(verification["checks"]),
                verification["notice"],
            ))
            status = "approved"
        else:
            status = "declined"
        connection.execute("""
            UPDATE deal_room_document_requests
            SET status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (status, request_id))
    return status


def get_deal_room_shared_document(database, room_id, request_id, user_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("""
            SELECT d.filename, d.content_type, d.content,
                   d.trust_score, d.risk_level, d.checks_json, d.notice,
                   d.shared_at
            FROM deal_room_shared_documents d
            JOIN deal_room_document_requests r ON r.id = d.request_id
            JOIN deal_rooms room ON room.id = r.room_id
            WHERE r.id = ? AND r.room_id = ? AND r.status = 'approved'
              AND (room.investor_id = ? OR room.business_id = ?)
        """, (request_id, room_id, user_id, user_id)).fetchone()
    if row is None:
        return None
    result = dict(row)
    result["checks"] = json.loads(result.pop("checks_json"))
    return result


def list_deal_contacts(database, user):
    opposite_role = "business" if user["role"] == "investor" else "investor"
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT u.id, u.name, u.role, p.sector,
                   p.funding_amount
            FROM users u
            JOIN profiles p ON p.user_id = u.id
            WHERE u.role = ?
            ORDER BY u.name
        """, (opposite_role,)).fetchall()
    return [dict(row) for row in rows]


def dataset_deal_room_contacts(profiles, role):
    return [
        {
            "id": f"dataset:{role}:{profile.get('id') or profile.get('name')}",
            "name": str(profile.get("name") or "Unnamed profile"),
            "role": role,
            "sector": str(profile.get("sector") or "Unknown"),
            "contactable": False,
        }
        for profile in profiles
    ]


def create_or_get_deal_room(database, user, counterpart_id):
    if user["role"] not in {"investor", "business"} or user["id"] == counterpart_id:
        return None

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        counterpart = connection.execute("""
            SELECT u.id, u.role
            FROM users u
            JOIN profiles p ON p.user_id = u.id
            WHERE u.id = ?
        """, (counterpart_id,)).fetchone()
        if counterpart is None or counterpart["role"] == user["role"]:
            return None

        investor_id = user["id"] if user["role"] == "investor" else counterpart_id
        business_id = user["id"] if user["role"] == "business" else counterpart_id
        connection.execute(
            "INSERT OR IGNORE INTO deal_rooms (investor_id, business_id) VALUES (?, ?)",
            (investor_id, business_id),
        )
        room = connection.execute(
            "SELECT id FROM deal_rooms WHERE investor_id = ? AND business_id = ?",
            (investor_id, business_id),
        ).fetchone()
    return int(room["id"])


def list_deal_rooms(database, user_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT r.id AS room_id,
                   CASE WHEN r.investor_id = ? THEN b.id ELSE i.id END AS counterpart_id,
                   CASE WHEN r.investor_id = ? THEN b.name ELSE i.name END AS counterpart_name,
                   CASE WHEN r.investor_id = ? THEN b.role ELSE i.role END AS counterpart_role,
                   p.sector,
                   r.created_at,
                   r.updated_at
            FROM deal_rooms r
            JOIN users i ON i.id = r.investor_id
            JOIN users b ON b.id = r.business_id
            JOIN profiles p ON p.user_id = CASE WHEN r.investor_id = ? THEN b.id ELSE i.id END
            WHERE r.investor_id = ? OR r.business_id = ?
            ORDER BY r.updated_at DESC, r.id DESC
        """, (user_id, user_id, user_id, user_id, user_id, user_id)).fetchall()
    return [dict(row) for row in rows]


def list_deal_room_messages(database, room_id, user_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        room = connection.execute("""
            SELECT id FROM deal_rooms
            WHERE id = ? AND (investor_id = ? OR business_id = ?)
        """, (room_id, user_id, user_id)).fetchone()
        if room is None:
            return None
        rows = connection.execute("""
            SELECT m.id, m.sender_id, u.name AS sender_name, u.role AS sender_role,
                   m.text, m.created_at
            FROM deal_room_messages m
            JOIN users u ON u.id = m.sender_id
            WHERE m.room_id = ?
            ORDER BY m.id DESC
            LIMIT 100
        """, (room_id,)).fetchall()
    return [dict(row) for row in reversed(rows)]


def add_deal_room_message(database, room_id, user, text):
    text = text.strip()
    if not text:
        return None

    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        room = connection.execute("""
            SELECT id FROM deal_rooms
            WHERE id = ? AND (investor_id = ? OR business_id = ?)
        """, (room_id, user["id"], user["id"])).fetchone()
        if room is None:
            return None
        cursor = connection.execute("""
            INSERT INTO deal_room_messages (room_id, sender_id, text)
            VALUES (?, ?, ?)
        """, (room_id, user["id"], text))
        connection.execute(
            "UPDATE deal_rooms SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (room_id,),
        )
        message = connection.execute("""
            SELECT m.id, m.sender_id, u.name AS sender_name, u.role AS sender_role,
                   m.text, m.created_at
            FROM deal_room_messages m
            JOIN users u ON u.id = m.sender_id
            WHERE m.id = ?
        """, (cursor.lastrowid,)).fetchone()
    return dict(message)
