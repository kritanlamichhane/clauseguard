import re
from typing import Any, Dict, List, Optional
import numpy as np

from backend.pipeline import classifier as clf_mod

_STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "for", "on", "with",
    "by", "at", "from", "as", "is", "are", "was", "were", "be", "been",
    "being", "this", "that", "these", "those", "it", "its", "any", "all",
    "shall", "may", "will", "not", "no", "such", "under", "upon",
}


def _extract_candidate_words(text: str, max_candidates: int = 24) -> List[str]:
    """Extracts unique content words/tokens from a clause for occlusion attribution."""
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-']*", text)
    seen = set()
    candidates = []
    for tok in tokens:
        low = tok.lower()
        if len(low) <= 2 or low in _STOPWORDS or low in seen:
            continue
        seen.add(low)
        candidates.append(tok)
        if len(candidates) >= max_candidates:
            break
    return candidates


def _mask_word(text: str, word: str) -> str:
    """Replaces whole-word occurrences of `word` with a neutral placeholder."""
    pattern = re.compile(rf"\b{re.escape(word)}\b", flags=re.IGNORECASE)
    return pattern.sub("", text).replace("  ", " ").strip()


def explain_clause_prediction(
    clause_text: str,
    top_k: int = 5,
    rule_matches: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Computes offline phrase/word-level attribution (XAI) for a clause.

    Uses batched leave-one-out occlusion over the fine-tuned ONNX Transformer
    classifier when available, measuring the probability drop for the predicted
    class when each content word is occluded. Also merges any regex rule keywords.
    """
    if not clause_text or not clause_text.strip():
        return {"method": "none", "clause_type": "General", "confidence": 0.0, "highlights": []}

    highlights: List[Dict[str, Any]] = []
    method = "rule_heuristic"
    pred_label = "General"
    base_conf = 0.0

    candidates = _extract_candidate_words(clause_text)

    if clf_mod._init_onnx_classifier() and candidates:
        try:
            tokenizer = clf_mod._onnx_clf_tokenizer
            session = clf_mod._onnx_clf_session
            id2label = clf_mod._onnx_id2label or {}

            masked_texts = [_mask_word(clause_text, w) for w in candidates]
            batch_texts = [clause_text] + masked_texts

            encoded = tokenizer(
                batch_texts,
                padding=True,
                truncation=True,
                max_length=256,
                return_tensors="np",
            )
            input_names = {inp.name for inp in session.get_inputs()}
            ort_inputs = {k: v for k, v in encoded.items() if k in input_names}
            logits = session.run(None, ort_inputs)[0]
            probs = clf_mod._softmax(logits)

            base_probs = probs[0]
            pred_id = int(np.argmax(base_probs))
            base_conf = float(base_probs[pred_id])
            pred_label = id2label.get(pred_id, "General")

            # Importance = drop in predicted class probability when word is removed
            drops = np.maximum(0.0, base_conf - probs[1:, pred_id])
            max_drop = float(np.max(drops)) if len(drops) > 0 else 0.0

            scored = []
            for word, drop in zip(candidates, drops):
                norm_score = float(drop / max_drop) if max_drop > 1e-6 else 0.0
                if norm_score >= 0.15:
                    scored.append({"phrase": word, "score": round(norm_score, 2)})

            scored.sort(key=lambda x: x["score"], reverse=True)
            highlights = scored[:top_k]
            method = "onnx_occlusion"
        except Exception as e:
            print(f"[WARNING] explainer.py: ONNX occlusion failed ({e}); falling back to rule highlights.")

    # Merge any regex rule keywords if present
    if rule_matches:
        existing_lower = {h["phrase"].lower() for h in highlights}
        for m in rule_matches:
            kw = (m.get("matched_keyword") or m.get("matched_pattern") or "").strip()
            if kw and kw.lower() not in existing_lower and len(kw) <= 40:
                highlights.insert(0, {"phrase": kw, "score": 1.0})
                existing_lower.add(kw.lower())
        highlights = highlights[:top_k]

    return {
        "method": method,
        "clause_type": pred_label,
        "confidence": round(base_conf, 2),
        "highlights": highlights,
    }
