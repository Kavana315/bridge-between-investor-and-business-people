from pathlib import Path
from typing import Optional
import hashlib
import secrets
import sqlite3

import joblib
import pandas as pd
from fastapi import FastAPI, File, UploadFile, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "artifacts" / "stacking_pipeline.joblib"
STARTUP_DATA = ROOT / "dataset" / "startup_data_sample.csv"
FUNDING_DATA = ROOT / "Investor–Business Matching dataset" / "ai_startup_funding_sample.csv"
STATIC_FILE = ROOT / "static" / "index.html"

app = FastAPI(title="Bridge Between Investors and Business People")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

messages = []
sessions = {}
DATABASE_PATH = ROOT / "app.db"


def init_database():
    with sqlite3.connect(DATABASE_PATH) as connection:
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


def password_hash(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, digest = stored_hash.split("$", 1)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
        return secrets.compare_digest(candidate, digest)
    except ValueError:
        return False


init_database()


class EntrepreneurProfile(BaseModel):
    problem_statement: str = Field(min_length=3)
    solution: str = Field(min_length=3)
    sector: str
    funding_required: float = Field(gt=0)
    team_size: int = Field(default=1, ge=1)
    founded_year: int = Field(default=2026, ge=1900, le=2100)


class ChatMessage(BaseModel):
    sender: str = Field(min_length=1)
    text: str = Field(min_length=1)


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2)
    email: str = Field(min_length=5)
    password: str = Field(min_length=6)
    role: str
    organization: str = ""


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileRequest(BaseModel):
    sector: str
    funding_amount: float = Field(gt=0)
    business_idea: str = ""
    investment_interest: str = ""
    team_size: int = Field(default=1, ge=1)
    founded_year: int = Field(default=2026, ge=1900, le=2100)


def ensure_model():
    if not MODEL_PATH.exists():
        import train_model
        train_model.train()


def load_investors() -> pd.DataFrame:
    if FUNDING_DATA.exists():
        df = pd.read_csv(FUNDING_DATA)
        df = df[df["lead_investor"].notna() & (df["lead_investor"].astype(str).str.strip() != "")]
        if not df.empty:
            profiles = []
            for investor, group in df.groupby("lead_investor"):
                sectors = sorted(set(str(v) for v in group["sector"].dropna()))
                amounts = pd.to_numeric(group["amount_usd"], errors="coerce").dropna()
                if len(amounts) == 0:
                    continue
                median = float(amounts.median())
                profiles.append({
                    "name": str(investor),
                    "focus": ", ".join(sectors[:4]),
                    "sector": sectors[0] if sectors else "General",
                    "min_funding": float(max(0, median * 0.25)),
                    "max_funding": float(max(median * 2.5, median)),
                    "typical_stage": str(group["stage"].dropna().mode().iloc[0]) if not group["stage"].dropna().empty else "Growth",
                })
            if profiles:
                return pd.DataFrame(profiles).drop_duplicates(subset="name")

    return pd.DataFrame([
        {"name": "Green Capital", "focus": "FinTech SaaS payments", "sector": "FinTech", "min_funding": 500000, "max_funding": 5000000, "typical_stage": "Seed"},
        {"name": "Health Horizon Ventures", "focus": "HealthTech biotech medical", "sector": "HealthTech", "min_funding": 1000000, "max_funding": 10000000, "typical_stage": "Series A"},
        {"name": "Agri Growth Fund", "focus": "AgriTech food sustainability", "sector": "AgriTech", "min_funding": 250000, "max_funding": 4000000, "typical_stage": "Seed"},
        {"name": "LearnForward Capital", "focus": "EdTech education learning", "sector": "EdTech", "min_funding": 300000, "max_funding": 3500000, "typical_stage": "Pre-seed"},
        {"name": "Commerce Catalyst", "focus": "E-commerce retail marketplace", "sector": "E-commerce", "min_funding": 200000, "max_funding": 6000000, "typical_stage": "Seed"},
    ])


ensure_model()
model = joblib.load(MODEL_PATH)
investors = load_investors()


@app.get("/")
def home():
    return FileResponse(STATIC_FILE)


@app.post("/api/register")
def register(request: RegisterRequest):
    if request.role not in {"investor", "business"}:
        raise HTTPException(status_code=400, detail="Role must be investor or business")

    email = request.email.strip().lower()
    try:
        with sqlite3.connect(DATABASE_PATH) as connection:
            cursor = connection.execute(
                "INSERT INTO users (name, email, password_hash, role, organization) VALUES (?, ?, ?, ?, ?)",
                (request.name.strip(), email, password_hash(request.password), request.role, request.organization.strip()),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    token = secrets.token_urlsafe(32)
    sessions[token] = {"id": user_id, "name": request.name.strip(), "email": email, "role": request.role, "organization": request.organization.strip()}
    return {"token": token, "user": sessions[token]}


@app.post("/api/login")
def login(request: LoginRequest):
    email = request.email.strip().lower()
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

    if row is None or not verify_password(request.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = secrets.token_urlsafe(32)
    user = {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"], "organization": row["organization"] or ""}
    sessions[token] = user
    return {"token": token, "user": user}


@app.get("/api/me")
def me(authorization: Optional[str] = Header(default=None)):
    token = authorization.replace("Bearer ", "", 1) if authorization else ""
    user = sessions.get(token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"user": user}


def authenticated_user(authorization: Optional[str]):
    token = authorization.replace("Bearer ", "", 1) if authorization else ""
    user = sessions.get(token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


@app.post("/api/profile")
def save_profile(request: ProfileRequest, authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute("""
            INSERT INTO profiles (user_id, sector, funding_amount, business_idea, investment_interest, team_size, founded_year)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                sector=excluded.sector,
                funding_amount=excluded.funding_amount,
                business_idea=excluded.business_idea,
                investment_interest=excluded.investment_interest,
                team_size=excluded.team_size,
                founded_year=excluded.founded_year,
                updated_at=CURRENT_TIMESTAMP
        """, (user["id"], request.sector, request.funding_amount, request.business_idea,
              request.investment_interest, request.team_size, request.founded_year))
    return {"status": "saved", "profile": request.dict()}


@app.get("/api/profile")
def get_profile(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM profiles WHERE user_id = ?", (user["id"],)).fetchone()
    return {"profile": dict(row) if row else None}


@app.get("/api/health")
def health():
    return {"status": "ok", "model_loaded": model is not None, "investor_profiles": len(investors)}


@app.post("/api/predict")
def predict(profile: EntrepreneurProfile):
    data = pd.DataFrame([{
        "problem_statement": profile.problem_statement,
        "solution": profile.solution,
        "sector": profile.sector,
        "funding_required": profile.funding_required,
    }])
    probability = float(model.predict_proba(data)[0, 1])
    return {
        "success_probability": round(probability, 4),
        "confidence_percentage": round(probability * 100, 2),
        "prediction": "High potential" if probability >= 0.60 else "Needs improvement" if probability >= 0.40 else "Low confidence",
    }


@app.post("/api/match")
def match(profile: EntrepreneurProfile):
    text = f"{profile.sector} {profile.problem_statement} {profile.solution}"
    corpus = (investors["sector"].fillna("") + " " + investors["focus"].fillna("")).tolist() + [text]
    vectorizer = TfidfVectorizer(stop_words="english")
    vectors = vectorizer.fit_transform(corpus)
    text_similarity = cosine_similarity(vectors[-1], vectors[:-1]).ravel()

    in_range = (
        (investors["min_funding"] <= profile.funding_required)
        & (profile.funding_required <= investors["max_funding"])
    ).astype(float).to_numpy()
    scores = (0.70 * text_similarity) + (0.30 * in_range)

    matches = investors.copy()
    matches["match_score"] = scores
    matches = matches.sort_values(["match_score", "name"], ascending=[False, True]).head(5)
    return {"matches": matches.to_dict(orient="records")}


@app.post("/api/verify-document")
async def verify_document(file: UploadFile = File(...)):
    content = await file.read()
    name = (file.filename or "document").lower()
    content_lower = content[:100000].decode("utf-8", errors="ignore").lower()

    score = 20
    checks = {}
    checks["file_present"] = bool(content)
    checks["size_check"] = 100 <= len(content) <= 10_000_000
    checks["identity_terms"] = any(word in content_lower or word in name for word in ("pan", "gst", "registration", "cin", "certificate", "incorporation"))
    checks["financial_terms"] = any(word in content_lower for word in ("revenue", "balance", "profit", "fund", "financial", "tax"))
    checks["legal_terms"] = any(word in content_lower or word in name for word in ("agreement", "contract", "license", "mou", "legal"))

    if checks["file_present"]:
        score += 10
    if checks["size_check"]:
        score += 15
    if checks["identity_terms"]:
        score += 25
    if checks["financial_terms"]:
        score += 20
    if checks["legal_terms"]:
        score += 10

    score = min(score, 100)
    return {
        "filename": file.filename,
        "trust_score": score,
        "risk_level": "High trust" if score >= 75 else "Review required" if score >= 50 else "Low trust",
        "checks": checks,
        "notice": "Demo verification only; not a substitute for certified legal or financial due diligence.",
    }


@app.post("/api/deal-room/messages")
def add_message(message: ChatMessage):
    item = {"sender": message.sender, "text": message.text}
    messages.append(item)
    return item


@app.get("/api/deal-room/messages")
def get_messages():
    return {"messages": messages[-100:]}
