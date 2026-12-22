import json
import os
import joblib
import numpy as np
import pandas as pd
from typing import Tuple, Dict, Any, Optional
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import train_test_split
from sklearn.metrics import classification_report

from backend.core.config import CLASSIFIER_ONNX_DIR, DATA_DIR

MODEL_PATH = os.path.join(DATA_DIR, "training_data", "clause_classifier.joblib")
VECTORIZER_PATH = os.path.join(DATA_DIR, "training_data", "tfidf_vectorizer.joblib")
TRAINING_CSV = os.path.join(DATA_DIR, "training_data", "clauses.csv")

_onnx_clf_session = None
_onnx_clf_tokenizer = None
_onnx_id2label: Optional[Dict[int, str]] = None
_use_onnx_clf: Optional[bool] = None


def _init_onnx_classifier() -> bool:
    """Loads fine-tuned Legal-BERT ONNX classifier if exported in data/clause_classifier_onnx/."""
    global _onnx_clf_session, _onnx_clf_tokenizer, _onnx_id2label, _use_onnx_clf
    if _use_onnx_clf is not None:
        return _use_onnx_clf

    model_file = os.path.join(CLASSIFIER_ONNX_DIR, "model.onnx")
    label_map_file = os.path.join(CLASSIFIER_ONNX_DIR, "label_map.json")
    if not os.path.exists(model_file) or not os.path.exists(label_map_file):
        _use_onnx_clf = False
        return False

    try:
        import onnxruntime as ort
        from transformers import AutoTokenizer

        with open(label_map_file, "r", encoding="utf-8") as f:
            label_map = json.load(f)
        _onnx_id2label = {int(k): v for k, v in label_map["id2label"].items()}
        _onnx_clf_tokenizer = AutoTokenizer.from_pretrained(
            CLASSIFIER_ONNX_DIR, local_files_only=True
        )
        _onnx_clf_session = ort.InferenceSession(
            model_file, providers=["CPUExecutionProvider"]
        )
        _use_onnx_clf = True
        return True
    except Exception as e:
        print(f"[WARNING] classifier.py: Could not load ONNX Legal-BERT classifier ({e}); falling back to TF-IDF.")
        _use_onnx_clf = False
        return False


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits, axis=-1, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=-1, keepdims=True)


def train_classifier():
    """
    Trains the baseline Logistic Regression model to classify clause types.
    Pipeline: raw text -> TF-IDF vectors -> Logistic Regression -> label
    """
    if not os.path.exists(TRAINING_CSV):
        raise FileNotFoundError(f"Training dataset not found at {TRAINING_CSV}")

    df = pd.read_csv(TRAINING_CSV)

    X_train, X_test, y_train, y_test = train_test_split(
        df["text"], df["label"], test_size=0.25, random_state=42
    )

    vectorizer = TfidfVectorizer(stop_words="english")
    X_train_vec = vectorizer.fit_transform(X_train)
    X_test_vec = vectorizer.transform(X_test)

    model = LogisticRegression(max_iter=1000)
    model.fit(X_train_vec, y_train)

    predictions = model.predict(X_test_vec)
    print("=== Model Evaluation ===")
    print(classification_report(y_test, predictions, zero_division=0))

    os.makedirs(os.path.dirname(MODEL_PATH), exist_ok=True)
    joblib.dump(model, MODEL_PATH)
    joblib.dump(vectorizer, VECTORIZER_PATH)
    print(f"\nModel saved to {MODEL_PATH}")

    return model, vectorizer


def load_classifier() -> Tuple[Optional[LogisticRegression], Optional[TfidfVectorizer]]:
    """Loads the saved TF-IDF + LogisticRegression baseline from disk."""
    if not os.path.exists(MODEL_PATH) or not os.path.exists(VECTORIZER_PATH):
        return None, None
    try:
        model = joblib.load(MODEL_PATH)
        vectorizer = joblib.load(VECTORIZER_PATH)
        return model, vectorizer
    except Exception as e:
        print(f"[WARNING] classifier.py: Could not load trained classifier: {e}")
        return None, None


def predict_clause_type(clause_text: str, model=None, vectorizer=None) -> Dict[str, Any]:
    """
    Predicts the type of a single clause.
    Uses fine-tuned Legal-BERT (ONNX) when available and no explicit sklearn model is passed;
    otherwise falls back to TF-IDF + Logistic Regression.
    """
    if model is None and vectorizer is None and _init_onnx_classifier():
        try:
            encoded = _onnx_clf_tokenizer(
                [clause_text],
                padding=True,
                truncation=True,
                max_length=256,
                return_tensors="np",
            )
            input_names = {inp.name for inp in _onnx_clf_session.get_inputs()}
            ort_inputs = {k: v for k, v in encoded.items() if k in input_names}
            logits = _onnx_clf_session.run(None, ort_inputs)[0]
            probs = _softmax(logits)[0]
            pred_id = int(np.argmax(probs))
            return {
                "clause_type": _onnx_id2label.get(pred_id, "General"),
                "confidence": round(float(probs[pred_id]), 2),
            }
        except Exception as e:
            print(f"[WARNING] classifier.py: ONNX prediction failed ({e}); falling back to TF-IDF.")

    if model is None or vectorizer is None:
        model, vectorizer = load_classifier()

    if model is None or vectorizer is None:
        return {"clause_type": "General", "confidence": 0.0}

    try:
        vec = vectorizer.transform([clause_text])
        prediction = model.predict(vec)[0]
        confidence = max(model.predict_proba(vec)[0])
        return {"clause_type": prediction, "confidence": round(float(confidence), 2)}
    except Exception as e:
        print(f"[WARNING] classifier.py: Prediction failed: {e}")
        return {"clause_type": "General", "confidence": 0.0}
