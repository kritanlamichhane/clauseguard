import os
from typing import Optional, List, Dict, Any
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from backend.core.config import MODEL_DIR
from backend.pipeline.constants import RISKY_REFERENCE_CLAUSES

_onnx_session = None
_tokenizer = None
_onnx_ref_matrix: Optional[np.ndarray] = None
_use_onnx: Optional[bool] = None

_vectorizer: Optional[TfidfVectorizer] = None
_tfidf_ref_matrix = None


def _init_onnx_engine() -> bool:
    """Initializes ONNX Runtime + HuggingFace tokenizer for all-MiniLM-L6-v2."""
    global _onnx_session, _tokenizer, _onnx_ref_matrix, _use_onnx
    if _use_onnx is not None:
        return _use_onnx

    model_file = os.path.join(MODEL_DIR, "model.onnx")
    if not os.path.exists(model_file):
        _use_onnx = False
        return False

    try:
        import onnxruntime as ort
        from transformers import AutoTokenizer

        _tokenizer = AutoTokenizer.from_pretrained(MODEL_DIR, local_files_only=True)
        _onnx_session = ort.InferenceSession(
            model_file, providers=["CPUExecutionProvider"]
        )
        _use_onnx = True

        ref_texts = [item[0] for item in RISKY_REFERENCE_CLAUSES]
        _onnx_ref_matrix = _encode_onnx(ref_texts)
        if _onnx_ref_matrix is None:
            _use_onnx = False
            return False
        return True
    except Exception as e:
        print(f"[WARN] similarity.py: Could not initialize ONNX embedding engine ({e}); using TF-IDF fallback.")
        _use_onnx = False
        return False


def _encode_onnx(texts: List[str]) -> Optional[np.ndarray]:
    """Generates L2-normalized sentence embeddings via ONNX Runtime mean pooling."""
    if not texts or _onnx_session is None or _tokenizer is None:
        return None

    encoded = _tokenizer(
        texts,
        padding=True,
        truncation=True,
        max_length=256,
        return_tensors="np",
    )

    input_names = {inp.name for inp in _onnx_session.get_inputs()}
    ort_inputs = {k: v for k, v in encoded.items() if k in input_names}
    outputs = _onnx_session.run(None, ort_inputs)
    token_embeddings = outputs[0]  # (batch, seq_len, hidden_dim)

    attention_mask = encoded["attention_mask"]
    mask_expanded = np.expand_dims(attention_mask, axis=-1).astype(np.float32)
    sum_embeddings = np.sum(token_embeddings * mask_expanded, axis=1)
    sum_mask = np.clip(np.sum(mask_expanded, axis=1), a_min=1e-9, a_max=None)
    pooled = sum_embeddings / sum_mask

    norms = np.linalg.norm(pooled, axis=1, keepdims=True)
    norms = np.clip(norms, a_min=1e-9, a_max=None)
    return (pooled / norms).astype(np.float32)


def _get_tfidf_vectorizer_and_matrix():
    """Fallback TF-IDF vectorizer and reference similarity matrix."""
    global _vectorizer, _tfidf_ref_matrix
    if _vectorizer is None:
        ref_texts = [item[0] for item in RISKY_REFERENCE_CLAUSES]
        _vectorizer = TfidfVectorizer(ngram_range=(1, 3), sublinear_tf=True)
        _tfidf_ref_matrix = _vectorizer.fit_transform(ref_texts)
    return _vectorizer, _tfidf_ref_matrix


def cos_similarity(v1: np.ndarray, v2: np.ndarray) -> float:
    """Compute cosine similarity between two 1D vectors."""
    if v1 is None or v2 is None:
        return 0.0
    dot_prod = np.dot(v1, v2)
    norm_v1 = np.linalg.norm(v1)
    norm_v2 = np.linalg.norm(v2)
    if norm_v1 == 0 or norm_v2 == 0:
        return 0.0
    return float(dot_prod / (norm_v1 * norm_v2))


def get_embeddings_batch(texts: List[str]) -> Optional[np.ndarray]:
    """Computes normalized sentence embeddings (ONNX all-MiniLM-L6-v2, with TF-IDF fallback)."""
    if not texts:
        return None
    try:
        if _init_onnx_engine():
            return _encode_onnx(texts)
        vectorizer, _ = _get_tfidf_vectorizer_and_matrix()
        return vectorizer.transform(texts).toarray()
    except Exception as e:
        print(f"[WARN] similarity.py: Error generating vector representations: {e}")
        return None


def get_embedding(text: str) -> Optional[np.ndarray]:
    """Helper to compute a single 1D vector representation."""
    batch = get_embeddings_batch([text])
    if batch is not None and len(batch) > 0:
        return batch[0]
    return None


def find_similar_risky_clause(
    clause_text: str, threshold: Optional[float] = None
) -> Optional[Dict[str, Any]]:
    """
    Compares a single clause against all known risky reference clauses using
    ONNX all-MiniLM-L6-v2 embeddings (with TF-IDF fallback).
    """
    if not clause_text or not clause_text.strip():
        return None

    try:
        if _init_onnx_engine() and _onnx_ref_matrix is not None:
            effective_threshold = 0.55 if threshold is None else threshold
            clause_vec = _encode_onnx([clause_text])
            if clause_vec is None:
                return None
            sims = np.dot(clause_vec, _onnx_ref_matrix.T)[0]
        else:
            effective_threshold = 0.45 if threshold is None else threshold
            vectorizer, ref_matrix = _get_tfidf_vectorizer_and_matrix()
            clause_vec = vectorizer.transform([clause_text])
            sims = cosine_similarity(clause_vec, ref_matrix)[0]

        best_idx = int(np.argmax(sims))
        best_score = float(sims[best_idx])

        if best_score >= effective_threshold:
            matched_text, risk_type, risk_level = RISKY_REFERENCE_CLAUSES[best_idx]
            return {
                "risk_type": risk_type,
                "risk_level": risk_level,
                "similarity_score": round(best_score, 2),
                "matched_reference": matched_text,
            }
    except Exception as e:
        print(f"[WARN] similarity.py: Error in find_similar_risky_clause: {e}")

    return None


def find_similar_for_all_clauses(
    clauses: List[str], threshold: Optional[float] = None
) -> List[Dict[str, Any]]:
    """
    Batch comparison: compares all clauses against risky reference clauses in one matrix multiply.
    """
    if not clauses:
        return []

    try:
        if _init_onnx_engine() and _onnx_ref_matrix is not None:
            effective_threshold = 0.55 if threshold is None else threshold
            clause_matrix = _encode_onnx(clauses)
            if clause_matrix is None:
                return [{"clause_text": c, "similarity_match": None} for c in clauses]
            sim_matrix = np.dot(clause_matrix, _onnx_ref_matrix.T)
        else:
            effective_threshold = 0.45 if threshold is None else threshold
            vectorizer, ref_matrix = _get_tfidf_vectorizer_and_matrix()
            clause_matrix = vectorizer.transform(clauses)
            sim_matrix = cosine_similarity(clause_matrix, ref_matrix)

        best_indices = np.argmax(sim_matrix, axis=1)
        best_scores = np.max(sim_matrix, axis=1)

        results = []
        for i, clause in enumerate(clauses):
            score = float(best_scores[i])
            idx = int(best_indices[i])
            if score >= effective_threshold:
                matched_text, risk_type, risk_level = RISKY_REFERENCE_CLAUSES[idx]
                match = {
                    "risk_type": risk_type,
                    "risk_level": risk_level,
                    "similarity_score": round(score, 2),
                    "matched_reference": matched_text,
                }
            else:
                match = None
            results.append({"clause_text": clause, "similarity_match": match})
        return results
    except Exception as e:
        print(f"[WARN] similarity.py: Error in batch similarity: {e}")
        return [{"clause_text": c, "similarity_match": None} for c in clauses]
