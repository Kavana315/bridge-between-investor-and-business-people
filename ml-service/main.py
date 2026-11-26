
from fastapi import FastAPI
from pydantic import BaseModel
import joblib, pandas as pd
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

app = FastAPI(title="Bridge ML Service")
model = joblib.load("startup_success_model.pkl")
encoder = SentenceTransformer("all-MiniLM-L6-v2")

class StartupInput(BaseModel):
    problem_statement: str
    solution: str
    sector: str
    funding_required: float

class MatchInput(BaseModel):
    pitch: str
    investor_theses: list[str]

@app.get("/")
def health():
    return {"status": "ok"}

@app.post("/predict")
def predict(data: StartupInput):
    df = pd.DataFrame([data.dict()])
    prob = model.predict_proba(df)[:, 1][0]
    return {"success_probability": float(prob)}

@app.post("/match")
def match(data: MatchInput):
    ent_vec = encoder.encode([data.pitch])
    inv_vecs = encoder.encode(data.investor_theses)
    sims = cosine_similarity(ent_vec, inv_vecs)[0]
    ranked = sorted(enumerate(sims), key=lambda x: -x[1])
    return {"matches": [{"investor_index": i, "score": float(s)} for i, s in ranked]}
