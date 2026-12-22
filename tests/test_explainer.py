import io
from fastapi.testclient import TestClient

from backend.main import app
from backend.pipeline.explainer import explain_clause_prediction

client = TestClient(app)


def test_explain_clause_prediction_returns_highlights():
    clause = "Vendor shall indemnify Client against all third-party claims and unlimited damages."
    res = explain_clause_prediction(clause, top_k=5)
    assert isinstance(res, dict)
    assert res["method"] in {"onnx_occlusion", "rule_heuristic"}
    assert isinstance(res["highlights"], list)
    assert len(res["highlights"]) >= 1
    for h in res["highlights"]:
        assert "phrase" in h and "score" in h
        assert 0.0 <= h["score"] <= 1.0


def test_explain_clause_prediction_merges_rule_keywords():
    clause = "Either party may terminate upon written notice."
    rule_matches = [{"risk_type": "Termination", "risk_level": "medium", "matched_keyword": "terminate"}]
    res = explain_clause_prediction(clause, top_k=5, rule_matches=rule_matches)
    phrases = [h["phrase"].lower() for h in res["highlights"]]
    assert "terminate" in phrases


def test_analyze_endpoint_includes_xai_fields():
    sample = b"1. Indemnification. Vendor shall indemnify Client against all losses without limitation."
    file_payload = ("xai_test.txt", io.BytesIO(sample), "text/plain")
    resp = client.post("/analyze", files={"file": file_payload})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_clauses"] >= 1
    first_clause = data["clauses"][0]
    assert "xai_highlights" in first_clause
    assert "xai_method" in first_clause
    assert "classification_confidence" in first_clause
    assert isinstance(first_clause["xai_highlights"], list)
