import sqlite3


def _value(profile, key):
    return profile[key] if isinstance(profile, dict) else getattr(profile, key)


def _title_from_problem(problem_statement):
    title = " ".join(str(problem_statement or "").split())
    return title[:77] + "..." if len(title) > 80 else title or "Business idea"


def init_business_ideas_schema(connection):
    connection.execute("""
        CREATE TABLE IF NOT EXISTS business_ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            problem_statement TEXT NOT NULL,
            solution TEXT NOT NULL,
            sector TEXT NOT NULL,
            funding_required REAL NOT NULL,
            is_primary INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        )
    """)
    connection.execute("""
        CREATE INDEX IF NOT EXISTS idx_business_ideas_user_id
        ON business_ideas(user_id, id)
    """)

    legacy_profiles = connection.execute("""
        SELECT p.user_id, p.business_idea, p.business_solution,
               p.sector, p.funding_amount
        FROM profiles p
        JOIN users u ON u.id = p.user_id
        WHERE u.role = 'business'
          AND TRIM(COALESCE(p.business_idea, '')) != ''
          AND NOT EXISTS (
              SELECT 1 FROM business_ideas i
              WHERE i.user_id = p.user_id AND i.is_primary = 1
          )
    """).fetchall()
    for user_id, problem, solution, sector, funding in legacy_profiles:
        connection.execute("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution,
                sector, funding_required, is_primary
            )
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (
            user_id,
            _title_from_problem(problem),
            problem,
            solution or "",
            sector,
            funding,
        ))


def list_business_ideas(database, user_id):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT id, user_id, title, problem_statement, solution,
                   sector, funding_required, is_primary, created_at, updated_at
            FROM business_ideas
            WHERE user_id = ?
            ORDER BY is_primary DESC, id
        """, (user_id,)).fetchall()
    return [dict(row) for row in rows]


def create_business_idea(database, user_id, idea):
    with sqlite3.connect(database) as connection:
        cursor = connection.execute("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution,
                sector, funding_required
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            _value(idea, "title").strip(),
            _value(idea, "problem_statement").strip(),
            _value(idea, "solution").strip(),
            _value(idea, "sector"),
            _value(idea, "funding_required"),
        ))
        idea_id = cursor.lastrowid
    return next(
        saved for saved in list_business_ideas(database, user_id)
        if saved["id"] == idea_id
    )


def save_primary_business_idea(connection, user_id, profile):
    problem = _value(profile, "business_idea").strip()
    solution = _value(profile, "business_solution").strip()
    if not problem:
        return
    values = (
        _title_from_problem(problem),
        problem,
        solution,
        _value(profile, "sector"),
        _value(profile, "funding_amount"),
    )
    existing = connection.execute("""
        SELECT id FROM business_ideas
        WHERE user_id = ? AND is_primary = 1
        ORDER BY id LIMIT 1
    """, (user_id,)).fetchone()
    if existing:
        connection.execute("""
            UPDATE business_ideas
            SET title = ?, problem_statement = ?, solution = ?,
                sector = ?, funding_required = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        """, (*values, existing[0]))
    else:
        connection.execute("""
            INSERT INTO business_ideas (
                user_id, title, problem_statement, solution,
                sector, funding_required, is_primary
            )
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (user_id, *values))
