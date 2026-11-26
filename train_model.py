from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, StackingClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "dataset" / "startup_data_sample.csv"
ARTIFACT = ROOT / "artifacts" / "stacking_pipeline.joblib"


def train():
    if not DATASET.exists():
        raise FileNotFoundError(f"Dataset not found: {DATASET}")

    df = pd.read_csv(DATASET)
    required = {"problem_statement", "solution", "sector", "funding_required", "success"}
    missing = required.difference(df.columns)
    if missing:
        raise ValueError(f"Missing dataset columns: {sorted(missing)}")

    X = df[["problem_statement", "solution", "sector", "funding_required"]]
    y = df["success"].astype(int)

    preprocessor = ColumnTransformer([
        ("problem_tfidf", TfidfVectorizer(max_features=500, stop_words="english"), "problem_statement"),
        ("solution_tfidf", TfidfVectorizer(max_features=500, stop_words="english"), "solution"),
        ("sector_ohe", OneHotEncoder(handle_unknown="ignore"), ["sector"]),
        ("funding_scaler", StandardScaler(), ["funding_required"]),
    ])

    base_estimators = [
        ("lr", LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)),
        ("rf", RandomForestClassifier(n_estimators=200, max_depth=8, class_weight="balanced", random_state=42)),
    ]

    model = Pipeline([
        ("preprocessor", preprocessor),
        ("classifier", StackingClassifier(
            estimators=base_estimators,
            final_estimator=LogisticRegression(max_iter=1000),
            cv=5,
            n_jobs=-1,
        ))
    ])

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.20, random_state=42, stratify=y
    )
    model.fit(X_train, y_train)
    accuracy = model.score(X_test, y_test)

    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, ARTIFACT)
    print(f"Model trained and saved to {ARTIFACT}")
    print(f"Test accuracy: {accuracy:.3%}")


if __name__ == "__main__":
    train()
