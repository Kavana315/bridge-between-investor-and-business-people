from pathlib import Path
from typing import Optional
import hashlib
import mimetypes
import secrets
import sqlite3
from urllib.parse import quote

import pandas as pd
from fastapi import FastAPI, File, UploadFile, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, ValidationInfo, field_validator
from text_validation import description_validation_error
from verification import (
    MAX_DOCUMENT_SIZE,
    validate_document_upload,
    verify_document_content,
)
from deal_room import (
    add_deal_room_message,
    create_or_get_deal_room,
    dataset_deal_room_contacts,
    create_deal_room_document_request,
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
FUNDING_DATA = ROOT / "Investor–Business Matching dataset" / "ai_startup_funding_sample.csv"
STATIC_FILE = ROOT / "static" / "index.html"
LOGO_FILE = ROOT / "static" / "bridge-logo.svg"

app = FastAPI(title="Bridge Between Investors and Business People")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
    team_size: int = Field(default=1, ge=1, le=10)
    founded_year: int = Field(default=2026, ge=1900, le=2100)

    @field_validator("problem_statement", "solution")
    @classmethod
    def validate_description(cls, value: str, info: ValidationInfo) -> str:
        label = " ".join(info.field_name.split("_")).capitalize()
        error = description_validation_error(value, label)
        if error:
            raise ValueError(error)
        return value


class SelectedBusinessPredictionRequest(BaseModel):
    business_id: str = Field(min_length=1)
    sector: str
    available_funding: float = Field(gt=0)


class InvestorMatchRequest(BaseModel):
    sector: str
    funding_required: float = Field(gt=0)
    idea_id: Optional[int] = Field(default=None, gt=0)


class DealRoomRequest(BaseModel):
    counterpart_id: int = Field(gt=0)


class DealRoomMessage(BaseModel):
    text: str = Field(min_length=1)


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2)
    email: str = Field(min_length=5)
    password: str = Field(min_length=6)
    role: str


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileRequest(BaseModel):
    sector: str
    funding_amount: float = Field(gt=0)
    business_idea: str = ""
    business_solution: str = ""
    investment_interest: str = ""
    team_size: int = Field(default=1, ge=1, le=10)
    founded_year: Optional[int] = None


class BusinessIdeaRequest(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    problem_statement: str = Field(min_length=3)
    solution: str = Field(min_length=3)
    sector: str
    funding_required: float = Field(gt=0)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        title = value.strip()
        if len(title) < 2:
            raise ValueError("Idea title must contain at least 2 characters")
        return title

    @field_validator("problem_statement", "solution")
    @classmethod
    def validate_idea_description(cls, value: str, info: ValidationInfo) -> str:
        label = " ".join(info.field_name.split("_")).capitalize()
        error = description_validation_error(value, label)
        if error:
            raise ValueError(error)
        return value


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
                    "all_sectors": ", ".join(sectors),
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


def load_funded_businesses() -> pd.DataFrame:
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
            "company_domain": str(group["company_domain"].dropna().iloc[0]) if group["company_domain"].notna().any() else "",
            "source": "Historical funding dataset",
            "funding_type": "Median reported funding",
        })
    return pd.DataFrame(businesses)


investors = load_investors()
funded_businesses = load_funded_businesses()


@app.get("/")
def home():
    return FileResponse(STATIC_FILE)


@app.get("/bridge-logo.svg", include_in_schema=False)
def bridge_logo():
    return FileResponse(LOGO_FILE, media_type="image/svg+xml")


@app.post("/api/register")
def register(request: RegisterRequest):
    if request.role not in {"investor", "business"}:
        raise HTTPException(status_code=400, detail="Role must be investor or business")

    email = request.email.strip().lower()
    try:
        with sqlite3.connect(DATABASE_PATH) as connection:
            cursor = connection.execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (request.name.strip(), email, password_hash(request.password), request.role),
            )
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    token = secrets.token_urlsafe(32)
    sessions[token] = {"id": user_id, "name": request.name.strip(), "email": email, "role": request.role}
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
    user = {"id": row["id"], "name": row["name"], "email": row["email"], "role": row["role"]}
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
    if user["role"] == "business":
        for value, label in (
            (request.business_idea, "Problem statement"),
            (request.business_solution, "Solution"),
        ):
            error = description_validation_error(value, label)
            if error:
                raise HTTPException(status_code=422, detail=error)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.execute("""
            INSERT INTO profiles (user_id, sector, funding_amount, business_idea, business_solution, investment_interest, team_size, founded_year)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                sector=excluded.sector,
                funding_amount=excluded.funding_amount,
                business_idea=excluded.business_idea,
                business_solution=excluded.business_solution,
                investment_interest=excluded.investment_interest,
                team_size=excluded.team_size,
                founded_year=excluded.founded_year,
                updated_at=CURRENT_TIMESTAMP
        """, (user["id"], request.sector, request.funding_amount, request.business_idea,
              request.business_solution, request.investment_interest, request.team_size, request.founded_year))
        if user["role"] == "business":
            save_primary_business_idea(connection, user["id"], request)
    profile = request.model_dump()
    profile["business_ideas"] = (
        list_business_ideas(DATABASE_PATH, user["id"])
        if user["role"] == "business"
        else []
    )
    return {"status": "saved", "profile": profile}


@app.get("/api/profile")
def get_profile(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM profiles WHERE user_id = ?", (user["id"],)).fetchone()
    if row is None:
        return {"profile": None}
    profile = dict(row)
    profile.pop("document_content", None)
    profile["document"] = {
        "filename": profile.pop("document_filename", None),
        "content_type": profile.pop("document_content_type", None),
        "uploaded_at": profile.pop("document_uploaded_at", None),
    }
    if profile["document"]["filename"] is None:
        profile["document"] = None
    profile["business_ideas"] = (
        list_business_ideas(DATABASE_PATH, user["id"])
        if user["role"] == "business"
        else []
    )
    return {"profile": profile}


@app.get("/api/business-ideas")
def get_business_ideas(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    if user["role"] != "business":
        raise HTTPException(
            status_code=403,
            detail="Idea submissions are only available for business accounts",
        )
    return {"business_ideas": list_business_ideas(DATABASE_PATH, user["id"])}


@app.post("/api/business-ideas")
def add_business_idea(
    request: BusinessIdeaRequest,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    if user["role"] != "business":
        raise HTTPException(
            status_code=403,
            detail="Idea submissions are only available for business accounts",
        )
    with sqlite3.connect(DATABASE_PATH) as connection:
        profile_exists = connection.execute(
            "SELECT 1 FROM profiles WHERE user_id = ?", (user["id"],)
        ).fetchone()
    if profile_exists is None:
        raise HTTPException(
            status_code=400,
            detail="Complete your business profile before adding another idea",
        )
    idea = create_business_idea(DATABASE_PATH, user["id"], request)
    return {"business_idea": idea}


@app.post("/api/profile/document")
async def upload_profile_document(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    content = await file.read(MAX_DOCUMENT_SIZE + 1)
    try:
        filename = validate_document_upload(file.filename or "", content)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    with sqlite3.connect(DATABASE_PATH) as connection:
        profile_exists = connection.execute(
            "SELECT 1 FROM profiles WHERE user_id = ?", (user["id"],)
        ).fetchone()
        if profile_exists is None:
            raise HTTPException(status_code=400, detail="Complete your profile before uploading a document")
        connection.execute("""
            UPDATE profiles
            SET document_filename = ?, document_content_type = ?,
                document_content = ?, document_uploaded_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
        """, (filename, file.content_type or "application/octet-stream", content, user["id"]))
    return {
        "document": {
            "filename": filename,
            "content_type": file.content_type or "application/octet-stream",
        }
    }


@app.get("/api/profile/document")
def get_profile_document(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("""
            SELECT document_filename, document_content_type, document_uploaded_at
            FROM profiles WHERE user_id = ?
        """, (user["id"],)).fetchone()
    if row is None or not row["document_filename"]:
        return {"document": None}
    return {
        "document": {
            "filename": row["document_filename"],
            "content_type": row["document_content_type"],
            "uploaded_at": row["document_uploaded_at"],
        }
    }


@app.post("/api/verify-profile-document")
def verify_profile_document(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    with sqlite3.connect(DATABASE_PATH) as connection:
        row = connection.execute("""
            SELECT document_filename, document_content
            FROM profiles WHERE user_id = ?
        """, (user["id"],)).fetchone()
    if row is None or not row[0] or not row[1]:
        raise HTTPException(status_code=404, detail="Upload a verification document to your profile first")
    try:
        result = verify_document_content(row[1], row[0], user["role"])
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"filename": row[0], **result}


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "prediction_method": "idea_readiness_assessment",
        "investor_profiles": len(investors),
    }


@app.post("/api/predict")
def predict(profile: EntrepreneurProfile):
    return assess_startup_idea(profile.problem_statement, profile.solution)


@app.post("/api/match")
def match(
    request: InvestorMatchRequest,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    if user["role"] != "business":
        raise HTTPException(status_code=403, detail="Investor matching is for business accounts")

    selected_idea = None
    selected_sector = request.sector
    selected_funding = request.funding_required
    if request.idea_id is not None:
        selected_idea = next(
            (
                idea
                for idea in list_business_ideas(DATABASE_PATH, user["id"])
                if idea["id"] == request.idea_id
            ),
            None,
        )
        if selected_idea is None:
            raise HTTPException(
                status_code=404,
                detail="Choose one of your saved business ideas",
            )
        selected_sector = selected_idea["sector"]
        selected_funding = selected_idea["funding_required"]

    try:
        registered_matches = rank_investor_matches(
            registered_investor_candidates(list_deal_contacts(DATABASE_PATH, user)),
            selected_sector,
            selected_funding,
        )
        historical_matches = rank_investor_matches(
            investors, selected_sector, selected_funding
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "idea": selected_idea,
        "matches": registered_matches.to_dict(orient="records"),
        "historical_matches": historical_matches.to_dict(orient="records"),
    }


@app.get("/api/business-match")
def match_businesses(
    authorization: Optional[str] = Header(default=None),
    sector: Optional[str] = None,
    available_funding: Optional[float] = None,
):
    user = authenticated_user(authorization)
    if user["role"] != "investor":
        raise HTTPException(status_code=403, detail="Business matching is for investor accounts")

    with sqlite3.connect(DATABASE_PATH) as connection:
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

    investor_profile = get_profile_for_user(user["id"])
    if investor_profile is None:
        raise HTTPException(status_code=400, detail="Complete your investor profile before matching businesses")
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
        "company_domain": "",
        "source": "Registered business",
        "funding_type": "Funding requested",
    } for row in rows])
    selected_sector = sector or investor_profile["sector"]
    funding_limit = (
        float(available_funding)
        if available_funding is not None
        else float(investor_profile["funding_amount"])
    )
    try:
        matches = rank_business_matches(
            registered_businesses, selected_sector, funding_limit
        )
        historical_matches = rank_business_matches(
            funded_businesses, selected_sector, funding_limit
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {
        "sector": selected_sector,
        "available_funding": funding_limit,
        "matches": matches.to_dict(orient="records"),
        "historical_matches": historical_matches.to_dict(orient="records"),
    }


@app.post("/api/predict-selected-business")
def predict_selected_business(
    request: SelectedBusinessPredictionRequest,
    authorization: Optional[str] = Header(default=None),
):
    match_result = match_businesses(
        authorization, request.sector, request.available_funding
    )
    selected = next(
        (
            business
            for business in (
                match_result["matches"] + match_result["historical_matches"]
            )
            if str(business["id"]) == request.business_id
        ),
        None,
    )
    if selected is None:
        raise HTTPException(
            status_code=404,
            detail="Select a business from the current matching results before predicting",
        )
    if not (selected.get("business_idea") or selected.get("business_solution")):
        raise HTTPException(
            status_code=422,
            detail="This business profile has not provided an idea to assess",
        )

    return {
        "business_id": request.business_id,
        "business_name": selected["name"],
        **assess_startup_idea(
            selected.get("business_idea") or "",
            selected.get("business_solution") or "",
        ),
    }


def get_profile_for_user(user_id: int):
    with sqlite3.connect(DATABASE_PATH) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM profiles WHERE user_id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=400, detail="Complete your investor profile first")
    return dict(row)


@app.post("/api/verify-document")
async def verify_document(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    content = await file.read(MAX_DOCUMENT_SIZE + 1)
    try:
        filename = validate_document_upload(file.filename or "", content)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    document_role = "business" if user["role"] == "investor" else "investor"
    try:
        result = verify_document_content(content, filename, document_role)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return {"filename": filename, **result}


@app.get("/api/deal-room/contacts")
def deal_room_contacts(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    dataset = investors if user["role"] == "business" else funded_businesses
    dataset_role = "investor" if user["role"] == "business" else "business"
    return {
        "contacts": list_deal_contacts(DATABASE_PATH, user),
        "dataset_profiles": dataset_deal_room_contacts(
            dataset.to_dict(orient="records"), dataset_role
        ),
    }


@app.get("/api/deal-room")
def deal_rooms(authorization: Optional[str] = Header(default=None)):
    user = authenticated_user(authorization)
    return {"rooms": list_deal_rooms(DATABASE_PATH, user["id"])}


@app.post("/api/deal-room")
def open_deal_room(
    request: DealRoomRequest,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    room_id = create_or_get_deal_room(DATABASE_PATH, user, request.counterpart_id)
    if room_id is None:
        raise HTTPException(
            status_code=404,
            detail="Choose a registered account with a completed profile from the other side",
        )
    return {"room_id": room_id}


@app.get("/api/deal-room/{room_id}/messages")
def deal_room_messages(
    room_id: int,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    room_messages = list_deal_room_messages(DATABASE_PATH, room_id, user["id"])
    if room_messages is None:
        raise HTTPException(status_code=404, detail="Deal room not found")
    return {"messages": room_messages}


@app.post("/api/deal-room/{room_id}/messages")
def send_deal_room_message(
    room_id: int,
    message: DealRoomMessage,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    if not message.text.strip():
        raise HTTPException(status_code=422, detail="Message cannot be blank")
    sent_message = add_deal_room_message(
        DATABASE_PATH, room_id, user, message.text
    )
    if sent_message is None:
        raise HTTPException(status_code=404, detail="Deal room not found")
    return sent_message


@app.get("/api/deal-room/{room_id}/documents")
def deal_room_documents(
    room_id: int,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    requests = list_deal_room_document_requests(
        DATABASE_PATH, room_id, user["id"]
    )
    if requests is None:
        raise HTTPException(status_code=404, detail="Deal room not found")
    return {"requests": requests}


@app.post("/api/deal-room/{room_id}/document-requests")
def request_deal_room_document(
    room_id: int,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    request_id = create_deal_room_document_request(
        DATABASE_PATH, room_id, user["id"]
    )
    if request_id is None:
        raise HTTPException(status_code=404, detail="Deal room not found")
    return {"request_id": request_id, "status": "pending"}


@app.post("/api/deal-room/{room_id}/document-requests/{request_id}/approve")
async def approve_deal_room_document_request(
    room_id: int,
    request_id: int,
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    requests = list_deal_room_document_requests(
        DATABASE_PATH, room_id, user["id"]
    )
    request = next(
        (item for item in requests or [] if item["request_id"] == request_id),
        None,
    )
    if request is None or request["owner_id"] != user["id"] or request["status"] != "pending":
        raise HTTPException(status_code=404, detail="Pending document request not found")

    content = await file.read(MAX_DOCUMENT_SIZE + 1)
    try:
        filename = validate_document_upload(file.filename or "", content)
        verification = verify_document_content(content, filename, user["role"])
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    try:
        status = respond_to_deal_room_document_request(
            DATABASE_PATH,
            room_id,
            request_id,
            user["id"],
            "approve",
            {
                "filename": filename,
                "content_type": mimetypes.guess_type(filename)[0] or "application/octet-stream",
                "content": content,
                "verification": verification,
            },
        )
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if status is None:
        raise HTTPException(status_code=404, detail="Pending document request not found")
    return {"request_id": request_id, "status": status, **verification, "filename": filename}


@app.post("/api/deal-room/{room_id}/document-requests/{request_id}/decline")
def decline_deal_room_document_request(
    room_id: int,
    request_id: int,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    status = respond_to_deal_room_document_request(
        DATABASE_PATH, room_id, request_id, user["id"], "decline"
    )
    if status is None:
        raise HTTPException(status_code=404, detail="Pending document request not found")
    return {"request_id": request_id, "status": status}


@app.get("/api/deal-room/{room_id}/documents/{request_id}/download")
def download_deal_room_document(
    room_id: int,
    request_id: int,
    authorization: Optional[str] = Header(default=None),
):
    user = authenticated_user(authorization)
    document = get_deal_room_shared_document(
        DATABASE_PATH, room_id, request_id, user["id"]
    )
    if document is None:
        raise HTTPException(status_code=404, detail="Shared document not found")
    return Response(
        content=document["content"],
        media_type=document["content_type"],
        headers={
            "Content-Disposition": (
                f"attachment; filename*=UTF-8''{quote(document['filename'])}"
            )
        },
    )
