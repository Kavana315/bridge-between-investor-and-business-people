from pathlib import Path
import hashlib
import secrets
import sqlite3

import joblib
import pandas as pd
import streamlit as st
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / "app.db"
MODEL_PATH = ROOT / "artifacts" / "stacking_pipeline.joblib"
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
                investment_interest TEXT DEFAULT '',
                team_size INTEGER DEFAULT 1,
                founded_year INTEGER,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (user_id) REFERENCES users(id)
            )
        """)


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


@st.cache_resource
def load_model():
    if not MODEL_PATH.exists():
        import train_model
        train_model.train()
    return joblib.load(MODEL_PATH)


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


init_database()

if "user" not in st.session_state:
    st.session_state.user = None


def register_user(name, email, password, role, organization):
    try:
        with sqlite3.connect(DATABASE) as connection:
            cursor = connection.execute(
                "INSERT INTO users (name,email,password_hash,role,organization) VALUES (?,?,?,?,?)",
                (name.strip(), email.strip().lower(), hash_password(password), role, organization.strip()),
            )
            user_id = cursor.lastrowid
        return {"id": user_id, "name": name.strip(), "email": email.strip().lower(), "role": role, "organization": organization.strip()}
    except sqlite3.IntegrityError:
        return None


def login_user(email, password):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM users WHERE email=?", (email.strip().lower(),)).fetchone()
    if row is None or not verify_password(password, row["password_hash"]):
        return None
    return {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"], "organization": row["organization"] or ""}


def get_profile(user_id):
    with sqlite3.connect(DATABASE) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM profiles WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def save_profile(user_id, sector, funding_amount, business_idea, investment_interest, team_size, founded_year):
    with sqlite3.connect(DATABASE) as connection:
        connection.execute("""
            INSERT INTO profiles (user_id,sector,funding_amount,business_idea,investment_interest,team_size,founded_year)
            VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET
                sector=excluded.sector,
                funding_amount=excluded.funding_amount,
                business_idea=excluded.business_idea,
                investment_interest=excluded.investment_interest,
                team_size=excluded.team_size,
                founded_year=excluded.founded_year,
                updated_at=CURRENT_TIMESTAMP
        """, (user_id, sector, funding_amount, business_idea, investment_interest, team_size, founded_year))


if st.session_state.user is None:
    st.title("Bridge")
    st.caption("Investor and business matching platform")
    tab_login, tab_register = st.tabs(["Login", "Register"])

    with tab_login:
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

    with tab_register:
        with st.form("register_form"):
            name = st.text_input("Full name")
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            role = st.radio("Account type", ["Business", "Investor"], horizontal=True)
            organization = st.text_input("Organization")
            submitted = st.form_submit_button("Create account", width="stretch")
        if submitted:
            if len(name.strip()) < 2 or len(password) < 6:
                st.error("Enter a name and a password with at least 6 characters")
            else:
                user = register_user(name, email, password, role.lower(), organization)
                if user:
                    st.session_state.user = user
                    st.success("Account created")
                    st.rerun()
                else:
                    st.error("An account with this email already exists")
    st.stop()

user = st.session_state.user

with st.sidebar:
    st.title("Bridge")
    st.write(f"**{user['name']}**")
    st.caption(user["role"].capitalize())
    if st.button("Logout", width="stretch"):
        st.session_state.user = None
        st.rerun()

profile = get_profile(user["id"])
if profile is None:
    st.subheader("Complete your profile")
    investor = user["role"] == "investor"
    with st.form("profile_form"):
        sector = st.selectbox("Interested sector", SECTORS)
        funding_label = "Amount willing to invest (USD)" if investor else "Funding required (USD)"
        funding_amount = st.number_input(funding_label, min_value=1, value=1000000, step=100000)
        business_idea = ""
        investment_interest = ""
        team_size = st.number_input("Team size", min_value=1, value=1, step=1)
        if investor:
            investment_interest = st.text_area("Investment interests")
            founded_year = st.number_input("Founded year", min_value=1900, max_value=2100, value=2026)
        else:
            business_idea = st.text_area("Business idea")
            founded_year = None
        submitted = st.form_submit_button("Save profile", width="stretch")
    if submitted:
        save_profile(user["id"], sector, funding_amount, business_idea, investment_interest, int(team_size), founded_year)
        st.success("Profile saved")
        st.rerun()
    st.stop()

st.title("Investor and business matching")
page = st.segmented_control("Section", ["Dashboard", "Success prediction", "Investor matching", "Trust verification", "Deal room"])

if page == "Dashboard":
    st.write("Welcome to your Bridge workspace.")
    left, right = st.columns(2)
    with left:
        st.metric("Account type", user["role"].capitalize())
    with right:
        st.metric("Preferred sector", profile["sector"])

elif page == "Success prediction":
    st.subheader("Startup success prediction")
    with st.form("prediction_form"):
        problem = st.text_area("Problem statement", "Small businesses need affordable access to digital inventory tools.")
        solution = st.text_area("Solution", "An AI platform that predicts demand and automates stock planning.")
        sector = st.selectbox("Sector", SECTORS, index=SECTORS.index(profile["sector"]) if profile["sector"] in SECTORS else 0)
        funding = st.number_input("Funding required (USD)", min_value=1, value=int(profile["funding_amount"]), step=100000)
        submitted = st.form_submit_button("Analyze startup", width="stretch")
    if submitted:
        data = pd.DataFrame([{ "problem_statement": problem, "solution": solution, "sector": sector, "funding_required": funding }])
        probability = float(load_model().predict_proba(data)[0, 1])
        st.metric("Success probability", f"{probability:.1%}")

elif page == "Investor matching":
    st.subheader("Investor matches")
    with st.form("matching_form"):
        problem = st.text_area("Pitch or problem", profile["business_idea"] or "We help small retailers manage inventory using predictive AI.")
        solution = st.text_area("Solution", "A subscription SaaS dashboard for demand forecasting and procurement.")
        sector = st.selectbox("Sector", SECTORS, index=SECTORS.index(profile["sector"]) if profile["sector"] in SECTORS else 0)
        funding = st.number_input("Funding required (USD)", min_value=1, value=int(profile["funding_amount"]), step=100000)
        submitted = st.form_submit_button("Find investors", width="stretch")
    if submitted:
        investors = load_investors()
        text = f"{sector} {problem} {solution}"
        corpus = (investors["sector"].fillna("") + " " + investors["focus"].fillna("")).tolist() + [text]
        vectors = TfidfVectorizer(stop_words="english").fit_transform(corpus)
        similarity = cosine_similarity(vectors[-1], vectors[:-1]).ravel()
        in_range = ((investors["min_funding"] <= funding) & (funding <= investors["max_funding"])).astype(float).to_numpy()
        matches = investors.copy()
        matches["match_score"] = 0.70 * similarity + 0.30 * in_range
        matches = matches.sort_values(["match_score", "name"], ascending=[False, True]).head(5)
        for index, row in enumerate(matches.itertuples(), 1):
            st.container(border=True).write(f"**{index}. {row.name}**  \n{row.focus}  \nMatch: {row.match_score:.1%} · {row.typical_stage}")

elif page == "Trust verification":
    st.subheader("Document trust verification")
    uploaded = st.file_uploader("Upload a business document", type=["pdf", "txt", "doc", "docx"])
    if uploaded:
        content = uploaded.read()
        filename = uploaded.name.lower()
        text = content[:100000].decode("utf-8", errors="ignore").lower()
        checks = {
            "File present": bool(content),
            "Size check": 100 <= len(content) <= 10_000_000,
            "Identity terms": any(word in text or word in filename for word in ("pan", "gst", "registration", "cin", "certificate", "incorporation")),
            "Financial terms": any(word in text for word in ("revenue", "balance", "profit", "fund", "financial", "tax")),
            "Legal terms": any(word in text or word in filename for word in ("agreement", "contract", "license", "mou", "legal")),
        }
        score = 20 + (10 if checks["File present"] else 0) + (15 if checks["Size check"] else 0) + (25 if checks["Identity terms"] else 0) + (20 if checks["Financial terms"] else 0) + (10 if checks["Legal terms"] else 0)
        st.metric("Trust score", f"{min(score, 100)}/100")
        st.dataframe(pd.DataFrame([{"Check": key, "Result": "Pass" if value else "Review"} for key, value in checks.items()],), width="stretch", hide_index=True)
        st.caption("Demo verification only; not a substitute for certified legal or financial due diligence.")

elif page == "Deal room":
    st.subheader("Structured deal room")
    if "deal_messages" not in st.session_state:
        st.session_state.deal_messages = []
    for message in st.session_state.deal_messages:
        with st.chat_message(message["role"]):
            st.write(message["text"])
    text = st.chat_input("Send a message")
    if text:
        st.session_state.deal_messages.append({"role": user["role"], "text": text})
        st.rerun()
