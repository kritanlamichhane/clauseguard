import io
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend.main import app
from backend.pipeline.doculattice_client import doculattice_schema_to_clauses
from backend.pipeline.extractor import extract_document

client = TestClient(app)

SAMPLE_DOCULATTICE_SCHEMA = {
    "schema_version": "1.0.0",
    "source_filename": "scanned_contract.pdf",
    "generated_at_utc": "2026-12-09T00:00:00Z",
    "total_pages": 1,
    "full_markdown": "",
    "pages": [
        {
            "page_num": 1,
            "width_px": 1654,
            "height_px": 2339,
            "dpi": 200,
            "blocks": [
                {
                    "block_id": 0,
                    "label": "Page-header",
                    "confidence": 0.95,
                    "bbox_px": [50, 20, 1600, 70],
                    "bbox_norm": [0.03, 0.01, 0.97, 0.03],
                    "text": "CONFIDENTIAL - PAGE 1",
                    "markdown": "CONFIDENTIAL - PAGE 1",
                    "table": None,
                },
                {
                    "block_id": 1,
                    "label": "Section-header",
                    "confidence": 0.92,
                    "bbox_px": [80, 120, 900, 170],
                    "bbox_norm": [0.05, 0.05, 0.54, 0.07],
                    "text": "1. Indemnification",
                    "markdown": "## 1. Indemnification",
                    "table": None,
                },
                {
                    "block_id": 2,
                    "label": "Text",
                    "confidence": 0.94,
                    "bbox_px": [80, 180, 1550, 300],
                    "bbox_norm": [0.05, 0.08, 0.94, 0.13],
                    "text": "Vendor shall indemnify Client against all third-party claims without cap.",
                    "markdown": "Vendor shall indemnify Client against all third-party claims without cap.",
                    "table": None,
                },
                {
                    "block_id": 3,
                    "label": "Table",
                    "confidence": 0.91,
                    "bbox_px": [80, 350, 1550, 600],
                    "bbox_norm": [0.05, 0.15, 0.94, 0.26],
                    "text": "Tier | Penalty\nLate > 30d | 15% monthly",
                    "markdown": "| Tier | Penalty |\n| --- | --- |\n| Late > 30d | 15% monthly |",
                    "table": {"num_rows": 2, "num_cols": 2, "html": "<table></table>", "grid": []},
                },
                {
                    "block_id": 4,
                    "label": "Page-footer",
                    "confidence": 0.96,
                    "bbox_px": [50, 2250, 1600, 2310],
                    "bbox_norm": [0.03, 0.96, 0.97, 0.99],
                    "text": "Page 1 of 1",
                    "markdown": "Page 1 of 1",
                    "table": None,
                },
            ],
        }
    ],
}


def test_doculattice_schema_to_clauses_filters_headers_and_preserves_tables():
    full_text, clauses = doculattice_schema_to_clauses(SAMPLE_DOCULATTICE_SCHEMA)

    assert "CONFIDENTIAL - PAGE 1" not in full_text
    assert "Page 1 of 1" not in full_text
    assert len(clauses) == 2

    assert clauses[0]["text"].startswith("1. Indemnification")
    assert "without cap" in clauses[0]["text"]
    assert clauses[0]["page_num"] == 1
    assert clauses[0]["is_table"] is False

    assert clauses[1]["text"].startswith("[Table]")
    assert "15% monthly" in clauses[1]["text"]
    assert clauses[1]["is_table"] is True


def test_extract_document_pdf_falls_back_to_pdfplumber_when_doculattice_offline():
    with patch("backend.pipeline.extractor.parse_with_doculattice", return_value=None):
        text, structured, source = extract_document("tests/sample_contract.pdf")
        assert source == "pdfplumber"
        assert structured is None
        assert "SAMPLE SERVICE AGREEMENT" in text


def test_analyze_image_uses_doculattice_pipeline():
    with patch("backend.pipeline.extractor.parse_with_doculattice", return_value=SAMPLE_DOCULATTICE_SCHEMA):
        file_payload = ("scanned_page.png", io.BytesIO(b"fake-png-bytes"), "image/png")
        response = client.post("/analyze", files={"file": file_payload})

    assert response.status_code == 200
    data = response.json()
    assert data["extraction_source"] == "doculattice"
    assert data["total_clauses"] == 2
    assert data["clauses"][0]["page_num"] == 1
    assert data["clauses"][1]["is_table"] is True


def test_doculattice_health_endpoint():
    response = client.get("/health/doculattice")
    assert response.status_code == 200
    body = response.json()
    assert "enabled" in body
    assert "reachable" in body
    assert "url" in body
