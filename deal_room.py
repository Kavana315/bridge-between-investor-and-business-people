import sqlite3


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
