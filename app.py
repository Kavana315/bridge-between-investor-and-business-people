from pathlib import Path
import hashlib
import mimetypes
import secrets
import sqlite3

import pandas as pd
import streamlit as st
from text_validation import description_validation_error
from verification import (
    validate_document_upload,
    verify_document_content,
)
from deal_room import (
    add_deal_room_message,
    create_or_get_deal_room,
    create_deal_room_document_request,
    dataset_deal_room_contacts,
    get_deal_room_shared_document,
    init_deal_room_schema,
    list_deal_contacts,
    list_deal_room_document_requests,
    list_deal_room_messages,
    list_deal_rooms,
    respond_to_deal_room_document_request,
)
from business_matching import (
    rank_business_matches,
    rank_investor_matches,
    registered_investor_candidates,
)
from business_ideas import (
    create_business_idea,
    init_business_ideas_schema,
    list_business_ideas,
    save_primary_business_idea,
)
from startup_idea_scoring import assess_startup_idea

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "app.db"
LOGO_FILE = ROOT / "static" / "bridge-logo.svg"
FUNDING_DATA = ROOT / "Investor–Business Matching dataset" / "ai_startup_funding_sample.csv"
SECTORS = ["FinTech", "HealthTech", "EdTech", "AgriTech", "SaaS", "E-commerce", "AI/ML"]

st.set_page_config(page_title="Bridge", page_icon=":material/hub:", layout="wide")


def init_database():
    with sqlite3.connect(DATABASE) as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                organization TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS profiles (
                user_id INTEGER PRIMARY KEY,
                sector TEXT NOT NULL,
                funding_amount REAL NOT NULL,
                business_idea TEXT DEFAULT '',
                business_solution TEXT DEFAULT '',
                investment_interest TEXT DEFAULT '',
                team_size INTEGER DEFAULT 1,
                founded_year INTEGER,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)
        profile_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(profiles)")
        }
        if "business_solution" not in profile_columns:
            connection.execute(
                "ALTER TABLE profiles ADD COLUMN business_solution TEXT DEFAULT ''"
            )
        for column, column_type in (
            ("document_filename", "TEXT"),
            ("document_content_type", "TEXT"),
            ("document_content", "BLOB"),
            ("document_uploaded_at", "TIMESTAMP"),
        ):
            if column not in profile_columns:
                connection.execute(
                    f"ALTER TABLE profiles ADD COLUMN {column} {column_type}"
                )
        init_business_ideas_schema(connection)
        init_deal_room_schema(connection)


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password, stored_hash):
    try:
        salt, digest = stored_hash.split("$", 1)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
        return secrets.compare_digest(candidate, digest)
    except (ValueError, AttributeError):
        return False


@st.cache_data
def load_investors():
    if FUNDING_DATA.exists():
        df = pd.read_csv(FUNDING_DATA)
        df = df[df["lead_investor"].notna() & (df["lead_investor"].astype(str).str.strip() != "")]
        profiles = []
        for investor, group in df.groupby("lead_investor"):
            sectors = sorted(set(str(value) for value in group["sector"].dropna()))
            amounts = pd.to_numeric(group["amount_usd"], errors="coerce").dropna()
            if not sectors or amounts.empty:
                continue
            median = float(amounts.median())
            stage = str(group["stage"].dropna().mode().iloc[0]) if not group["stage"].dropna().empty else "Growth"
            profiles.append({
                "name": str(investor), "sector": sectors[0], "focus": ", ".join(sectors[:4]),
                "all_sectors": ", ".join(sectors),
                "min_funding": max(0, median * 0.25), "max_funding": median * 2.5,
                "typical_stage": stage,
            })
        if profiles:
            return pd.DataFrame(profiles).drop_duplicates(subset="name")

    return pd.DataFrame([
        {"name": "Green Capital", "sector": "FinTech", "focus": "FinTech SaaS payments", "min_funding": 500000, "max_funding": 5000000, "typical_stage": "Seed"},
        {"name": "Health Horizon Ventures", "sector": "HealthTech", "focus": "HealthTech biotech medical", "min_funding": 1000000, "max_funding": 10000000, "typical_stage": "Series A"},
        {"name": "Agri Growth Fund", "sector": "AgriTech", "focus": "AgriTech food sustainability", "min_funding": 250000, "max_funding": 4000000, "typical_stage": "Seed"},
        {"name": "LearnForward Capital", "sector": "EdTech", "focus": "EdTech education learning", "min_funding": 300000, "max_funding": 3500000, "typical_stage": "Pre-seed"},
        {"name": "Commerce Catalyst", "sector": "E-commerce", "focus": "E-commerce retail marketplace", "min_funding": 200000, "max_funding": 6000000, "typical_stage": "Seed"},
    ])


@st.cache_data
def load_funded_businesses():
    if not FUNDING_DATA.exists():
        return pd.DataFrame()

    df = pd.read_csv(FUNDING_DATA)
    df["amount_usd"] = pd.to_numeric(df["amount_usd"], errors="coerce")
    df = df[
        df["company_name"].notna()
        & (df["company_name"].astype(str).str.strip() != "")
        & df["amount_usd"].gt(0)
    ]
    businesses = []
    for company, group in df.groupby("company_name"):
        dated = group.sort_values("announced_date", ascending=False)
        descriptions = dated["news_excerpt"].dropna().astype(str).str.strip()
        sectors = group["sector"].dropna().astype(str)
        stages = group["stage"].dropna().astype(str)
        country = group["country"].dropna().astype(str)
        city = group["city"].dropna().astype(str)
        amount = float(group["amount_usd"].median())
        sector = sectors.mode().iloc[0] if not sectors.empty else "General"
        stage = stages.mode().iloc[0] if not stages.empty else "Unknown"
        description = descriptions.iloc[0] if not descriptions.empty else ""
        if not description or description_validation_error(description, "Description"):
            description = ""
        businesses.append({
            "id": f"dataset:{company}",
            "name": str(company),
            "location": ", ".join(part.iloc[0] for part in (city, country) if not part.empty),
            "sector": sector,
            "funding_amount": amount,
            "business_idea": description[:1000],
            "business_solution": "",
            "stage": stage,
            "source": "Historical funding dataset",
            "funding_type": "Median reported funding",
        })
    return pd.DataFrame(businesses)


init_database()

if "user" not in st.session_state:
    st.session_state.user = None


def register_user(name, email, password, role):
    try:
        with sqlite3.connect(DATABASE) as connection:
            cursor = connection.execute(
                "INSERT INTO users (name,email,password_hash,role) VALUES (?,?,?,?)",
                (name.strip(), email.strip().lower(), hash_password(password), role),
            )
            user_id = cursor.lastrowid
        return {"id": user_id, "name": name.strip(), "email": email.strip().lower(), "role": role}
    except sqlite3.IntegrityError:
        return None


def login_user(email, password):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        return None
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}


def get_profile(user_id):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("""
            SELECT user_id, sector, funding_amount, business_idea, business_solution,
                   investment_interest, team_size, founded_year, document_filename,
                   document_content_type, document_uploaded_at
            FROM profiles WHERE user_id=?
        """, (user_id,)).fetchone()
    if row is None:
        return None
    profile = dict(row)
    with sqlite3.connect(DATABASE) as connection:
        role = connection.execute(
            "SELECT role FROM users WHERE id=?", (user_id,)
        ).fetchone()
    profile["business_ideas"] = (
        list_business_ideas(DATABASE, user_id)
        if role and role[0] == "business"
        else []
    )
    return profile


def get_profile_document(user_id):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("""
            SELECT document_filename, document_content
            FROM profiles WHERE user_id=?
        """, (user_id,)).fetchone()
    return dict(row) if row else None


def navigate_to_section(section):
    st.session_state.bridge_section = section


def save_profile(
    user_id,
    sector,
    funding_amount,
    business_idea,
    business_solution,
    investment_interest,
    team_size,
    founded_year,
    document_filename=None,
    document_content_type=None,
    document_content=None,
):
    with sqlite3.connect(DATABASE) as connection:
        connection.execute("""
            INSERT INTO profiles (
                user_id,sector,funding_amount,business_idea,business_solution,
                investment_interest,team_size,founded_year,document_filename,
                document_content_type,document_content,document_uploaded_at
            )
            VALUES (?,?,?,?,?,?,?,?,?,?,?,CASE WHEN ? IS NULL THEN NULL ELSE CURRENT_TIMESTAMP END)
            ON CONFLICT(user_id) DO UPDATE SET
                sector=excluded.sector,
                funding_amount=excluded.funding_amount,
                business_idea=excluded.business_idea,
                business_solution=excluded.business_solution,
                investment_interest=excluded.investment_interest,
                team_size=excluded.team_size,
                founded_year=excluded.founded_year,
                document_filename=COALESCE(excluded.document_filename, profiles.document_filename),
                document_content_type=COALESCE(excluded.document_content_type, profiles.document_content_type),
                document_content=COALESCE(excluded.document_content, profiles.document_content),
                document_uploaded_at=CASE
                    WHEN excluded.document_content IS NULL THEN profiles.document_uploaded_at
                    ELSE CURRENT_TIMESTAMP
                END,
                updated_at=CURRENT_TIMESTAMP
        """, (
            user_id, sector, funding_amount, business_idea, business_solution,
            investment_interest, team_size, founded_year, document_filename,
            document_content_type, document_content, document_content,
        ))
        role = connection.execute(
            "SELECT role FROM users WHERE id=?", (user_id,)
        ).fetchone()
        if role and role[0] == "business":
            save_primary_business_idea(connection, user_id, {
                "business_idea": business_idea,
                "business_solution": business_solution,
                "sector": sector,
                "funding_amount": funding_amount,
            })


def load_business_matches(sector, available_funding):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute("""
            SELECT u.id AS business_account_id, u.name, i.id AS idea_id,
                   COALESCE(i.title, 'Business profile') AS business_idea_title,
                   COALESCE(i.sector, p.sector) AS sector,
                   COALESCE(i.funding_required, p.funding_amount) AS funding_amount,
                   COALESCE(i.problem_statement, p.business_idea, '') AS business_idea,
                   COALESCE(i.solution, p.business_solution, '') AS business_solution
            FROM users u
            JOIN profiles p ON p.user_id = u.id
            LEFT JOIN business_ideas i ON i.user_id = u.id
            WHERE u.role = 'business'
            ORDER BY u.name, i.is_primary DESC, i.id
        """).fetchall()
    registered_businesses = pd.DataFrame([{
        "id": (
            f"idea:{row['idea_id']}"
            if row["idea_id"] is not None
            else f"profile:{row['business_account_id']}"
        ),
        "business_account_id": row["business_account_id"],
        "idea_id": row["idea_id"],
        "name": row["name"],
        "business_idea_title": row["business_idea_title"],
        "location": "",
        "sector": row["sector"],
        "funding_amount": row["funding_amount"],
        "business_idea": row["business_idea"] or "",
        "business_solution": row["business_solution"] or "",
        "stage": "",
        "source": "Registered business",
        "funding_type": "Funding requested",
    } for row in rows])
    return {
        "registered": rank_business_matches(
            registered_businesses, sector, available_funding
        ),
        "historical": rank_business_matches(
            load_funded_businesses(), sector, available_funding
        ),
    }


if st.session_state.user is None:
    st.space("large")
    left_gutter, auth_column, right_gutter = st.columns([1, 3.2, 1])
    with auth_column:
        with st.container(border=True):
            brand_column, form_column = st.columns(
                [0.9, 1.1], vertical_alignment="center"
            )
            with brand_column:
                st.image(LOGO_FILE, width=88, alt="Bridge connected-path logo")
                st.title("Bridge")
                st.caption("Investor and business matching platform")
                st.write(
                    "A clearer path from a promising idea to the right "
                    "investment conversation."
                )
                st.badge(
                    "Built for business and investors",
                    icon=":material/hub:",
                    color="blue",
                )
                st.space("small")
                st.caption("Explore matches · Assess ideas · Connect in deal rooms")

            with form_column:
                auth_mode = st.pills(
                    "Account access",
                    options=["Login", "Register"],
                    selection_mode="single",
                    default="Login",
                    required=True,
                    key="auth_mode",
                    label_visibility="collapsed",
                    width="stretch",
                )
                st.subheader(
                    "Welcome back" if auth_mode == "Login" else "Welcome to Bridge"
                )
                st.caption(
                    "Sign in to continue to your workspace."
                    if auth_mode == "Login"
                    else "Create an account to start connecting."
                )

                if auth_mode == "Login":
                    with st.form("login_form"):
                        email = st.text_input("Email")
                        password = st.text_input("Password", type="password")
                        submitted = st.form_submit_button("Login", width="stretch")
                    if submitted:
                        user = login_user(email, password)
                        if user:
                            st.session_state.user = user
                            st.rerun()
                        else:
                            st.error("Invalid email or password")
                else:
                    with st.form("register_form"):
                        name = st.text_input("Full name")
                        email = st.text_input("Email")
                        password = st.text_input("Password", type="password")
                        role = st.radio(
                            "Account type", ["Business", "Investor"], horizontal=True
                        )
                        submitted = st.form_submit_button(
                            "Create account", width="stretch"
                        )
                    if submitted:
                        if len(name.strip()) < 2 or len(password) < 6:
                            st.error("Enter a name and a password with at least 6 characters")
                        else:
                            user = register_user(name, email, password, role.lower())
                            if user:
                                st.session_state.user = user
                                st.success("Account created")
                                st.rerun()
                            else:
                                st.error("An account with this email already exists")
    st.stop()

user = st.session_state.user
profile = get_profile(user["id"])

if user["role"] == "investor":
    default_match_sector = (
        profile["sector"]
        if profile and profile["sector"] in SECTORS
        else SECTORS[0]
    )
    default_match_budget = int(profile["funding_amount"]) if profile else 1000000
    if "business_match_sector" not in st.session_state:
        st.session_state.business_match_sector = default_match_sector
    if "business_match_budget" not in st.session_state:
        st.session_state.business_match_budget = default_match_budget

with st.sidebar:
    st.image(LOGO_FILE, width=64, alt="Bridge connected-path logo")
    st.title("Bridge")
    st.write(f"**{user['name']}**")
    st.caption(user["role"].capitalize())
    if profile and st.button("Edit profile", width="stretch"):
        st.session_state.edit_profile = True
        st.rerun()
    if st.button("Logout", width="stretch"):
        st.session_state.user = None
        st.rerun()

if profile is None or st.session_state.get("edit_profile", False):
    st.subheader("Complete your profile" if profile is None else "Edit your profile")
    if st.button("Back to Login / Register", key="profile_back_to_auth", width="stretch"):
        st.session_state.user = None
        st.session_state.edit_profile = False
        st.rerun()
    investor = user["role"] == "investor"
    with st.form("profile_form"):
        current_sector = profile["sector"] if profile else SECTORS[0]
        sector = st.selectbox(
            "Interested sector",
            SECTORS,
            index=SECTORS.index(current_sector) if current_sector in SECTORS else 0,
        )
        funding_label = "Amount willing to invest (USD)" if investor else "Funding required (USD)"
        funding_amount = st.number_input(
            funding_label,
            min_value=1,
            value=int(profile["funding_amount"]) if profile else 1000000,
            step=100000,
        )
        business_idea = (profile["business_idea"] or "") if profile else ""
        business_solution = (profile["business_solution"] or "") if profile else ""
        founded_year = None
        team_size = st.number_input(
            "Team size (1-10 members)",
            min_value=1,
            max_value=10,
            value=int(profile["team_size"]) if profile else 1,
            step=1,
        )
        if not investor:
            business_idea = st.text_area("Business idea / problem", value=business_idea)
            business_solution = st.text_area("Business solution", value=business_solution)
        if profile and profile["document_filename"]:
            st.caption(
                f"Current document: {profile['document_filename']}. "
                "Upload another file to replace it."
            )
        profile_document = st.file_uploader(
            "Upload your verification document (PDF, TXT, or DOCX)",
            type=["pdf", "txt", "docx"],
            key=f"profile_document_{user['id']}",
        )
        st.caption(
            "Use synthetic/sample files only. Documents are stored in the local database, "
            "and checks are keyword-based demos, not identity verification."
        )
        submitted = st.form_submit_button("Save profile", width="stretch")
    if submitted:
        errors = [] if investor else [
            description_validation_error(business_idea, "Problem statement"),
            description_validation_error(business_solution, "Solution"),
        ]
        errors = [error for error in errors if error]
        if errors:
            for error in errors:
                st.error(error)
        else:
            document_filename = None
            document_content_type = None
            document_content = None
            try:
                if profile_document is not None:
                    document_content = profile_document.getvalue()
                    document_filename = validate_document_upload(
                        profile_document.name, document_content
                    )
                    document_content_type = profile_document.type
            except ValueError as error:
                st.error(str(error))
            else:
                save_profile(
                    user["id"], sector, funding_amount, business_idea,
                    business_solution, "", int(team_size),
                    founded_year, document_filename, document_content_type,
                    document_content,
                )
                st.session_state.edit_profile = False
                st.success("Profile saved")
                st.rerun()
    if not investor:
        if profile is None:
            st.info("Save your first business profile before adding more ideas.")
        else:
            st.divider()
            st.subheader("Your business ideas")
            for idea in list_business_ideas(DATABASE, user["id"]):
                label = "Primary idea" if idea["is_primary"] else "Additional idea"
                st.write(
                    f"**{idea['title']}** · {label} · {idea['sector']} · "
                    f"Funding: ${idea['funding_required']:,.0f}"
                )
            with st.form("add_business_idea_form"):
                idea_title = st.text_input("Idea title")
                idea_problem = st.text_area("Problem this idea addresses")
                idea_solution = st.text_area("Solution for this idea")
                idea_sector = st.selectbox("Idea sector", SECTORS, key="new_idea_sector")
                idea_funding = st.number_input(
                    "Funding required for this idea (USD)",
                    min_value=1,
                    value=100000,
                    step=100000,
                    key="new_idea_funding",
                )
                add_idea = st.form_submit_button("Add another idea", width="stretch")
            if add_idea:
                errors = [
                    "Idea title must contain at least 2 characters."
                    if len(idea_title.strip()) < 2 else None,
                    description_validation_error(
                        idea_problem, "Problem statement"
                    ),
                    description_validation_error(idea_solution, "Solution"),
                ]
                errors = [error for error in errors if error]
                if errors:
                    for error in errors:
                        st.error(error)
                else:
                    create_business_idea(DATABASE, user["id"], {
                        "title": idea_title,
                        "problem_statement": idea_problem,
                        "solution": idea_solution,
                        "sector": idea_sector,
                        "funding_required": idea_funding,
                    })
                    st.success("Business idea added.")
                    st.rerun()
    st.stop()

investor = user["role"] == "investor"
st.title("Bridge workspace", icon=":material/hub:")
st.caption(
    "Discover promising businesses and build investor relationships."
    if investor
    else "Shape your idea, find aligned investors, and build trusted relationships."
)
sections = (
    ["Dashboard", "Business matching", "Selected business assessment", "Business verification", "Deal room"]
    if investor else
    ["Dashboard", "Idea readiness assessment", "Investor matching", "Trust verification", "Deal room"]
)
section_icons = {
    "Dashboard": ":material/dashboard:",
    "Business matching": ":material/search:",
    "Selected business assessment": ":material/query_stats:",
    "Business verification": ":material/verified_user:",
    "Idea readiness assessment": ":material/lightbulb:",
    "Investor matching": ":material/troubleshoot:",
    "Trust verification": ":material/verified_user:",
    "Deal room": ":material/forum:",
}
with st.container(border=True):
    navigation_label, navigation_pills = st.columns(
        [1, 5], vertical_alignment="center"
    )
    with navigation_label:
        st.caption("WORKSPACE")
        st.write("Choose a section")
    with navigation_pills:
        page = st.pills(
            "Workspace section",
            options=sections,
            format_func=lambda section: (
                f"{section_icons[section]} {section}"
            ),
            selection_mode="single",
            default="Business matching" if investor else "Dashboard",
            required=True,
            key="bridge_section",
            label_visibility="collapsed",
            width="stretch",
            wrap=True,
        )

if page == "Dashboard":
    role_label = "Investor" if investor else "Business"
    with st.container(border=True):
        hero_text, hero_logo = st.columns([5, 1], vertical_alignment="center")
        with hero_text:
            st.caption(f"YOUR {role_label.upper()} WORKSPACE")
            st.header(
                "Find the right opportunity"
                if investor
                else "Move your business idea forward",
                divider="gray",
            )
            st.write(
                "Explore registered business profiles, assess a selected idea, "
                "and continue the conversation in a private deal room."
                if investor
                else "Assess your saved ideas, discover investors who fit your "
                "sector and funding needs, and continue in a private deal room."
            )
        with hero_logo:
            st.image(LOGO_FILE, width=88, alt="Bridge connected-path logo")

    saved_ideas = [] if investor else list_business_ideas(DATABASE, user["id"])
    open_rooms = list_deal_rooms(DATABASE, user["id"])
    metrics = st.columns(4)
    metrics[0].metric("Account", role_label)
    metrics[1].metric("Preferred sector", profile["sector"])
    metrics[2].metric(
        "Available capital" if investor else "Funding target",
        f"${profile['funding_amount']:,.0f}",
    )
    metrics[3].metric(
        "Open deal rooms" if investor else "Saved business ideas",
        len(open_rooms) if investor else len(saved_ideas),
    )

    st.subheader("Quick actions", icon=":material/bolt:")
    actions = (
        [
            (
                "Explore businesses",
                "Compare registered businesses and dataset references by sector and available capital.",
                "Business matching",
                ":material/search:",
            ),
            (
                "Assess a business",
                "Review readiness factors for the business you selected from matching.",
                "Selected business assessment",
                ":material/query_stats:",
            ),
            (
                "Open a deal room",
                "Continue with a registered business and request documents with consent.",
                "Deal room",
                ":material/forum:",
            ),
        ]
        if investor
        else [
            (
                "Assess your idea",
                "Choose one of your saved ideas and review its readiness factors.",
                "Idea readiness assessment",
                ":material/lightbulb:",
            ),
            (
                "Find investors",
                "Match your selected idea with registered investors by sector and funding.",
                "Investor matching",
                ":material/search:",
            ),
            (
                "Open a deal room",
                "Talk privately with a registered investor and share documents only after approval.",
                "Deal room",
                ":material/forum:",
            ),
        ]
    )
    action_columns = st.columns(3)
    for column, (title, description, destination, icon) in zip(
        action_columns, actions
    ):
        with column:
            with st.container(border=True, height="stretch"):
                st.subheader(title, icon=icon)
                st.write(description)
                st.button(
                    "Open section",
                    key=f"dashboard_action_{user['role']}_{destination}",
                    on_click=navigate_to_section,
                    args=(destination,),
                    width="stretch",
                )

    with st.container(border=True):
        st.subheader("Your profile at a glance", icon=":material/person:")
        left, right = st.columns(2)
        with left:
            st.write(f"**Account:** {user['name']}")
            st.write(f"**Sector:** {profile['sector']}")
        with right:
            if investor:
                st.write("**Matching preference:** Sector and available funding")
            else:
                st.write(f"**Business ideas saved:** {len(saved_ideas)}")
            st.write(
                "**Profile document:** Uploaded"
                if profile["document_filename"]
                else "**Profile document:** Not uploaded"
            )
        st.caption(
            "Document checks in this demo use keyword rules; an uploaded file "
            "or score is not proof of identity or document authenticity."
        )

elif page == "Business matching":
    st.subheader("Business matches")
    st.caption("Matches use your selected sector and available funding. Historical funding announcements are not proof that a company is currently fundraising.")

    def open_matched_business_room(account_id):
        room_id = create_or_get_deal_room(DATABASE, user, int(account_id))
        if room_id is None:
            st.session_state.business_match_room_error = (
                "Could not open a deal room with this business account."
            )
            return
        st.session_state.deal_room_selection = room_id
        st.session_state.deal_contact_option = f"account:{int(account_id)}"
        st.session_state.pop("business_match_room_error", None)
        st.session_state.bridge_section = "Deal room"

    if st.session_state.get("business_match_room_error"):
        st.error(st.session_state.business_match_room_error)

    if "business_match_sector" not in st.session_state:
        st.session_state.business_match_sector = profile["sector"]
    if "business_match_budget" not in st.session_state:
        st.session_state.business_match_budget = int(profile["funding_amount"])
    with st.form("business_match_filter_form"):
        st.selectbox("Sector", SECTORS, key="business_match_sector")
        st.number_input(
            "Available investment funding (USD)",
            min_value=1,
            step=100000,
            key="business_match_budget",
        )
        find_businesses = st.form_submit_button("Find matching businesses", width="stretch")
    if find_businesses:
        st.session_state.business_match_completed = True
        st.session_state.pop("selected_business_id", None)
        st.session_state.pop("selected_business_name", None)
    if not st.session_state.get("business_match_completed"):
        st.info("Choose your investment sector and available funding, then find matching businesses.")
    else:
        matches = load_business_matches(
            st.session_state.business_match_sector,
            st.session_state.business_match_budget,
        )
        if matches["registered"].empty and matches["historical"].empty:
            st.info("No businesses match this sector and funding amount. Try adjusting either filter.")
        else:
            if not matches["registered"].empty:
                st.subheader("Registered business profiles")
                for row in matches["registered"].itertuples():
                    with st.container(border=True):
                        st.write(f"**{row.name}**")
                        st.write(f"{row.sector} · {row.funding_type}: ${row.funding_amount:,.0f} · Match: {row.match_score:.1%}")
                        if row.business_idea_title:
                            st.write(f"**{row.business_idea_title}**")
                        st.write(f"Business idea: {row.business_idea or 'Not provided in the available listing.'}")
                        st.button(
                            "Open conversation",
                            key=f"open_matched_business_{row.business_account_id}",
                            on_click=open_matched_business_room,
                            args=(row.business_account_id,),
                            width="stretch",
                        )
                        has_idea = bool(row.business_idea or row.business_solution)
                        if st.button(
                            "Select for idea assessment",
                            key=f"select_business_{row.id}",
                            width="stretch",
                            disabled=not has_idea,
                        ):
                            st.session_state.selected_business_id = row.id
                            st.session_state.selected_business_name = row.name
                            st.success(f"{row.name} selected. Open Selected business assessment to evaluate it.")

            if not matches["historical"].empty:
                st.subheader("Historical business references")
                st.caption(
                    "These are dataset records, not registered Bridge accounts."
                )
                for row in matches["historical"].itertuples():
                    with st.container(border=True):
                        st.write(f"**{row.name}**")
                        location = row.location or "Location not provided"
                        st.write(f"{location} · {row.sector} · {row.funding_type}: ${row.funding_amount:,.0f}{' · ' + row.stage if row.stage else ''} · Match: {row.match_score:.1%}")
                        if getattr(row, "business_idea_title", None):
                            st.write(f"**{row.business_idea_title}**")
                        st.write(f"Business idea: {row.business_idea or 'Not provided in the available listing.'}")
                        if st.button("Select for idea assessment", key=f"select_business_{row.id}", width="stretch"):
                            st.session_state.selected_business_id = row.id
                            st.session_state.selected_business_name = row.name
                            st.success(f"{row.name} selected. Open Selected business assessment to evaluate it.")

elif page in {"Idea readiness assessment", "Selected business assessment"}:
    st.subheader("Startup idea readiness")
    if investor:
        if not st.session_state.get("business_match_completed"):
            st.info("Run Business Matching first, then select a business to predict.")
        else:
            selected_id = st.session_state.get("selected_business_id")
            default_match_sector = (
                profile["sector"]
                if profile and profile["sector"] in SECTORS
                else SECTORS[0]
            )
            match_sector = st.session_state.get(
                "business_match_sector", default_match_sector
            )
            match_budget = st.session_state.get(
                "business_match_budget",
                int(profile["funding_amount"]) if profile else 1000000,
            )
            matches = load_business_matches(
                match_sector,
                match_budget,
            )
            businesses = pd.concat(
                [matches["registered"], matches["historical"]],
                ignore_index=True,
            )
            selected_rows = businesses[businesses["id"] == selected_id]
            if selected_rows.empty:
                st.info("Select a business from Business Matching before running its prediction.")
            else:
                selected = selected_rows.iloc[0]
                st.write(f"Selected business: **{selected['name']}**")
                if st.button("Assess this business idea", width="stretch"):
                    assessment = assess_startup_idea(
                        selected["business_idea"] or "",
                        selected["business_solution"] or "",
                    )
                    st.metric("Idea readiness score", f"{assessment['readiness_score']}/100")
                    st.write(assessment["rating"])
                    st.dataframe(pd.DataFrame(assessment["factors"]), width="stretch", hide_index=True)
                    st.caption(assessment["notice"])
    else:
        ideas = list_business_ideas(DATABASE, user["id"])
        if not ideas:
            st.info("Save a business idea in your profile before assessing it.")
        else:
            selected_idea_id = st.selectbox(
                "Choose a saved business idea",
                [idea["id"] for idea in ideas],
                format_func=lambda idea_id: next(
                    f"{idea['title']} · {idea['sector']}"
                    for idea in ideas if idea["id"] == idea_id
                ),
                key="assessment_business_idea_id",
            )
            selected_idea = next(
                idea for idea in ideas if idea["id"] == selected_idea_id
            )
            st.write(f"**Problem:** {selected_idea['problem_statement']}")
            st.write(f"**Solution:** {selected_idea['solution']}")
            if st.button("Assess selected idea", width="stretch"):
                assessment = assess_startup_idea(
                    selected_idea["problem_statement"],
                    selected_idea["solution"],
                )
                st.metric("Idea readiness score", f"{assessment['readiness_score']}/100")
                st.write(assessment["rating"])
                st.dataframe(pd.DataFrame(assessment["factors"]), width="stretch", hide_index=True)
                st.caption(assessment["notice"])

elif page in {"Business verification", "Trust verification"}:
    document_role = "business" if investor else "investor"
    st.subheader("Business document verification" if investor else "Investor document verification")
    if profile.get("document_filename"):
        st.write(f"Profile document: **{profile['document_filename']}**")
        if st.button("Verify saved profile document", key="verify_profile_document"):
            try:
                saved_document = get_profile_document(user["id"])
                if not saved_document or not saved_document["document_content"]:
                    raise ValueError("The saved profile document is unavailable. Upload it again.")
                result = verify_document_content(
                    saved_document["document_content"],
                    saved_document["document_filename"],
                    user["role"],
                )
            except ValueError as error:
                st.error(str(error))
            else:
                st.metric("Profile document trust score", f"{result['trust_score']}/100")
                st.write(f"Document type checked: {result['verified_role'].capitalize()}")
                st.dataframe(pd.DataFrame([
                    {
                        "Check": key.replace("_", " ").title(),
                        "Result": "Pass" if value else "Review",
                    }
                    for key, value in result["checks"].items()
                ]), width="stretch", hide_index=True)
                st.caption(result["notice"])
    else:
        st.info("Upload a verification document in your profile to test it here.")
    uploaded = st.file_uploader(
        "Check another business document" if investor else "Check another investor document",
        type=["pdf", "txt", "docx"],
        key="counterparty_verification_document",
    )
    if uploaded:
        try:
            content = uploaded.getvalue()
            filename = validate_document_upload(uploaded.name, content)
            result = verify_document_content(content, filename, document_role)
        except ValueError as error:
            st.error(str(error))
        else:
            st.metric("Demo trust score", f"{result['trust_score']}/100")
            st.write(f"Document type checked: {document_role.capitalize()}")
            st.dataframe(pd.DataFrame([
                {
                    "Check": key.replace("_", " ").title(),
                    "Result": "Pass" if value else "Review",
                }
                for key, value in result["checks"].items()
            ]), width="stretch", hide_index=True)
            st.caption(result["notice"])

elif page == "Investor matching":
    st.subheader("Investor matches")
    ideas = list_business_ideas(DATABASE, user["id"])
    selected_idea_id = None
    if not ideas:
        st.info("Save a business idea in your profile before matching investors.")
    else:
        with st.form("matching_form"):
            selected_idea_id = st.selectbox(
                "Choose which idea to match",
                [idea["id"] for idea in ideas],
                format_func=lambda idea_id: next(
                    f"{idea['title']} · {idea['sector']} · "
                    f"${idea['funding_required']:,.0f}"
                    for idea in ideas if idea["id"] == idea_id
                ),
                key="matching_business_idea_id",
            )
            submitted = st.form_submit_button("Find investors", width="stretch")
        selected_idea = next(
            idea for idea in ideas if idea["id"] == selected_idea_id
        )
        with st.container(border=True):
            st.write(f"**Business idea:** {selected_idea['title']}")
            st.write(f"**Problem:** {selected_idea['problem_statement']}")
            st.write(f"**Funding required:** ${selected_idea['funding_required']:,.0f}")
        if submitted:
            try:
                registered_matches = rank_investor_matches(
                    registered_investor_candidates(list_deal_contacts(DATABASE, user)),
                    selected_idea["sector"],
                    selected_idea["funding_required"],
                )
                historical_matches = rank_investor_matches(
                    load_investors(),
                    selected_idea["sector"],
                    selected_idea["funding_required"],
                )
                st.session_state.investor_match_results = {
                    "idea_id": selected_idea_id,
                    "registered": registered_matches.to_dict(orient="records"),
                    "historical": historical_matches.to_dict(orient="records"),
                }
                st.session_state.pop("investor_match_room_error", None)
            except ValueError as error:
                st.session_state.pop("investor_match_results", None)
                st.error(str(error))

    def open_matched_investor_room(account_id):
        room_id = create_or_get_deal_room(DATABASE, user, int(account_id))
        if room_id is None:
            st.session_state.investor_match_room_error = (
                "Could not open a deal room with this investor account."
            )
            return
        st.session_state.deal_room_selection = room_id
        st.session_state.deal_contact_option = f"account:{int(account_id)}"
        st.session_state.pop("investor_match_room_error", None)
        st.session_state.bridge_section = "Deal room"

    if st.session_state.get("investor_match_room_error"):
        st.error(st.session_state.investor_match_room_error)

    match_results = st.session_state.get("investor_match_results")
    if match_results and match_results.get("idea_id") != selected_idea_id:
        match_results = None
    if match_results is None:
        st.info("Find investors for the selected idea to see registered accounts you can contact.")
    else:
        if not match_results["registered"]:
            st.info(
                "No registered investors match this sector and funding requirement. "
                "To open a two-way deal room, an investor must register with a "
                "completed profile that fits these criteria."
            )
        else:
            st.subheader("Registered investors")
            for index, row in enumerate(match_results["registered"], 1):
                with st.container(border=True):
                    st.write(
                        f"**{index}. {row['name']}**  \n"
                        f"Matched sector: {row['matched_sector']}  \n"
                        f"Available funding: up to ${row['max_funding']:,.0f}  \n"
                        f"Match: {row['match_score']:.1%}"
                    )
                    st.button(
                        "Open deal room",
                        key=f"open_matched_investor_{row['account_id']}",
                        on_click=open_matched_investor_room,
                        args=(row["account_id"],),
                        width="stretch",
                    )

        if match_results["historical"]:
            st.subheader("Historical investor references")
            st.caption(
                "These are dataset records, not registered Bridge accounts, "
                "so they cannot be contacted in a deal room."
            )
            for index, row in enumerate(match_results["historical"], 1):
                st.container(border=True).write(
                    f"**{index}. {row['name']}**  \n"
                    f"Matched sector: {row['matched_sector']}  \n"
                    f"Investment range: ${row['min_funding']:,.0f}–"
                    f"${row['max_funding']:,.0f}  \n"
                    f"Match: {row['match_score']:.1%} · {row['typical_stage']}"
                )

elif page == "Deal room":
    st.subheader("Investor–business deal room")
    st.caption("Messages are shared only between the investor and business in each conversation.")
    st.caption("Conversations opened by either participant are shared with both accounts.")
    st.caption(
        "Either participant may request a document. The document owner chooses "
        "whether to share it. Keyword-based document scores are demo checks, not "
        "identity or document authentication."
    )
    contacts = list_deal_contacts(DATABASE, user)
    if user["role"] == "business":
        dataset_source = load_investors()
        dataset_role = "investor"
    else:
        dataset_source = load_funded_businesses()
        dataset_role = "business"
    dataset_contacts = dataset_deal_room_contacts(
        dataset_source.to_dict(orient="records"), dataset_role
    )
    contacts_by_option = {
        f"account:{contact['id']}": contact for contact in contacts
    }
    dataset_by_option = {
        profile["id"]: profile for profile in dataset_contacts
    }
    contact_options = [*contacts_by_option, *dataset_by_option]

    def format_contact_option(option):
        if option in contacts_by_option:
            contact = contacts_by_option[option]
            return f"{contact['name']} · {contact['sector']}"
        profile = dataset_by_option[option]
        return (
            f"{profile['name']} · {profile['role']} · {profile['sector']} "
            "· dataset reference only"
        )

    if contact_options:
        contact = st.selectbox(
            "Start or open a conversation",
            contact_options,
            format_func=format_contact_option,
            key="deal_contact_option",
        )
        selected_contact = contacts_by_option.get(contact)
        if selected_contact is None:
            st.caption(
                "Dataset profiles are reference-only. They are not registered "
                "participants and cannot receive or reply to messages."
            )
        if st.button(
            "Open conversation",
            disabled=selected_contact is None,
            width="stretch",
        ):
            room_id = create_or_get_deal_room(
                DATABASE, user, selected_contact["id"]
            )
            if room_id is None:
                st.error("Could not open a conversation with this account.")
            else:
                st.session_state.deal_room_selection = room_id
                st.rerun()
    else:
        st.info("No opposite-side accounts with completed profiles are available yet.")

    rooms = list_deal_rooms(DATABASE, user["id"])
    if st.button("Refresh conversations", key="refresh_deal_rooms"):
        rooms = list_deal_rooms(DATABASE, user["id"])
        if rooms:
            st.session_state.deal_room_selection = rooms[0]["room_id"]
    if rooms:
        room_ids = [room["room_id"] for room in rooms]
        if st.session_state.get("deal_room_selection") not in room_ids:
            st.session_state.deal_room_selection = room_ids[0]
        selected_room_id = st.selectbox(
            "Conversation",
            room_ids,
            format_func=lambda room_id: next(
                f"{room['counterpart_name']} · {room['counterpart_role'].capitalize()}"
                for room in rooms if room["room_id"] == room_id
            ),
            key="deal_room_selection",
        )
        room_messages = list_deal_room_messages(
            DATABASE, selected_room_id, user["id"]
        ) or []
        for message in room_messages:
            message_role = "user" if message["sender_id"] == user["id"] else "assistant"
            with st.chat_message(message_role):
                st.caption(f"{message['sender_name']} · {message['sender_role'].capitalize()}")
                st.write(message["text"])

        st.subheader("Documents for this conversation")
        st.caption(
            "Either participant can request a document. When you receive a "
            "request, upload the requested file here and choose whether to share it."
        )
        st.button(
            "Refresh document requests",
            key=f"refresh_deal_documents_{selected_room_id}",
        )
        document_requests = list_deal_room_document_requests(
            DATABASE, selected_room_id, user["id"]
        )
        if document_requests is None:
            st.error("This conversation is no longer available.")
        else:
            outgoing_pending = any(
                request["requester_id"] == user["id"]
                and request["status"] == "pending"
                for request in document_requests
            )
            if st.button(
                f"Request a document from {rooms[room_ids.index(selected_room_id)]['counterpart_name']}",
                key=f"request_deal_document_{selected_room_id}",
                disabled=outgoing_pending,
                width="stretch",
            ):
                request_id = create_deal_room_document_request(
                    DATABASE, selected_room_id, user["id"]
                )
                if request_id is None:
                    st.error("Could not request a document for this conversation.")
                else:
                    st.success("Document request sent to the other participant.")
                    st.rerun()

            if outgoing_pending:
                st.info("Your document request is waiting for the other participant.")

            for document_request in document_requests:
                request_id = document_request["request_id"]
                status = document_request["status"]
                if status == "pending" and document_request["owner_id"] == user["id"]:
                    with st.container(border=True):
                        st.write(
                            f"**{document_request['requester_name']}** requested "
                            "a document. Upload it below to share it with them."
                        )
                        uploaded_document = st.file_uploader(
                            "Upload requested document (PDF, TXT, or DOCX)",
                            type=["pdf", "txt", "docx"],
                            key=f"deal_room_document_{selected_room_id}_{request_id}",
                            max_upload_size=10,
                        )
                        approve_column, decline_column = st.columns(2)
                        if approve_column.button(
                            "Share document and approve",
                            key=f"approve_deal_document_{request_id}",
                            disabled=uploaded_document is None,
                            width="stretch",
                        ):
                            try:
                                filename = validate_document_upload(
                                    uploaded_document.name,
                                    uploaded_document.getvalue(),
                                )
                                document_content = uploaded_document.getvalue()
                                verification = verify_document_content(
                                    document_content, filename, user["role"]
                                )
                                result = respond_to_deal_room_document_request(
                                    DATABASE,
                                    selected_room_id,
                                    request_id,
                                    user["id"],
                                    "approve",
                                    {
                                        "filename": filename,
                                        "content_type": (
                                            mimetypes.guess_type(filename)[0]
                                            or "application/octet-stream"
                                        ),
                                        "content": document_content,
                                        "verification": verification,
                                    },
                                )
                            except ValueError as error:
                                st.error(str(error))
                            else:
                                if result is None:
                                    st.error("This document request is no longer pending.")
                                else:
                                    st.success(
                                        "Document shared. "
                                        f"Demo verification score: "
                                        f"{verification['trust_score']}/100."
                                    )
                                    st.rerun()
                        if decline_column.button(
                            "Decline request",
                            key=f"decline_deal_document_{request_id}",
                            width="stretch",
                        ):
                            result = respond_to_deal_room_document_request(
                                DATABASE,
                                selected_room_id,
                                request_id,
                                user["id"],
                                "decline",
                            )
                            if result is None:
                                st.error("This document request is no longer pending.")
                            else:
                                st.rerun()
                elif status == "pending":
                    st.info(
                        f"Your document request to {document_request['owner_name']} "
                        "is pending."
                    )
                elif status == "declined":
                    st.caption(
                        f"{document_request['owner_name']} declined the document request."
                    )
                elif status == "approved":
                    with st.container(border=True):
                        st.write(
                            f"**Shared document:** {document_request['filename']} "
                            f"· Shared by {document_request['owner_name']}"
                        )
                        st.metric(
                            "Demo document check score",
                            f"{document_request['trust_score']}/100",
                        )
                        st.caption(document_request["notice"])
                        with st.expander("View document check results"):
                            st.json(document_request["checks"])
                        shared_document = get_deal_room_shared_document(
                            DATABASE,
                            selected_room_id,
                            request_id,
                            user["id"],
                        )
                        if shared_document is None:
                            st.error("The shared document is no longer available.")
                        else:
                            st.download_button(
                                "Download shared document",
                                data=shared_document["content"],
                                file_name=shared_document["filename"],
                                mime=shared_document["content_type"],
                                key=f"download_deal_document_{request_id}",
                                width="stretch",
                            )

        text = st.chat_input("Send a message to this account")
        if text:
            sent_message = add_deal_room_message(
                DATABASE, selected_room_id, user, text
            )
            if sent_message is None:
                st.error("This conversation is no longer available.")
            else:
                st.rerun()
    else:
        st.info("Open a conversation with a registered account to start messaging.")
