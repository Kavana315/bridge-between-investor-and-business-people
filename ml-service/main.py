
from pathlib import Path
import sys

from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer
from sklearn.metrics.pairwise import cosine_similarity

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from startup_idea_scoring import assess_startup_idea

app = FastAPI(title="Bridge ML Service")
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
    return assess_startup_idea(data.problem_statement, data.solution)

@app.post("/match")
def match(data: MatchInput):
    ent_vec = encoder.encode([data.pitch])
    inv_vecs = encoder.encode(data.investor_theses)
    sims = cosine_similarity(ent_vec, inv_vecs)[0]
    ranked = sorted(enumerate(sims), key=lambda x: -x[1])
    return {"matches": [{"investor_index": i, "score": float(s)} for i, s in ranked]}
