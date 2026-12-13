import os
from typing import Any, Dict, List, Optional, Tuple
import pdfplumber
from docx import Document

from backend.core.config import IMAGE_EXTENSIONS
from backend.pipeline.doculattice_client import (
    doculattice_schema_to_clauses,
    parse_with_doculattice,
)


def extract_from_pdf(file_path: str) -> str:
    text = ""
    with pdfplumber.open(file_path) as pdf:
        for page in pdf.pages:
            page_text = page.extract_text()
            if page_text:
                text += page_text + "\n"
    return text.strip()


def extract_from_docx(file_path: str) -> str:
    doc = Document(file_path)
    text = ""
    for paragraph in doc.paragraphs:
        if paragraph.text.strip():
            text += paragraph.text + "\n"
    return text.strip()


def extract_text(file_path: str) -> str:
    extension = os.path.splitext(file_path)[1].lower()

    if extension == ".pdf":
        return extract_from_pdf(file_path)
    elif extension == ".docx":
        return extract_from_docx(file_path)
    elif extension == ".txt":
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    else:
        raise ValueError(f"Unsupported file type: {extension}")


def extract_document(
    file_path: str,
) -> Tuple[str, Optional[List[Dict[str, Any]]], str]:
    """
    Extracts document text and optional layout-aware clauses.
    Returns (raw_text, structured_clauses_or_none, extraction_source).

    For PDFs and images, attempts DocuLattice first (YOLO11 layout + XY-Cut +
    PaddleOCR/PyMuPDF + Table-Transformer). Falls back to pdfplumber for PDFs
    if DocuLattice is disabled or unreachable.
    """
    extension = os.path.splitext(file_path)[1].lower()

    if extension in IMAGE_EXTENSIONS:
        schema = parse_with_doculattice(file_path)
        if not schema:
            raise RuntimeError(
                "DocuLattice service is required to process image contracts but is currently unreachable."
            )
        full_text, clauses = doculattice_schema_to_clauses(schema)
        return full_text, clauses, "doculattice"

    if extension == ".pdf":
        schema = parse_with_doculattice(file_path)
        if schema:
            full_text, clauses = doculattice_schema_to_clauses(schema)
            if full_text:
                return full_text, clauses, "doculattice"
        return extract_from_pdf(file_path), None, "pdfplumber"

    if extension == ".docx":
        return extract_from_docx(file_path), None, "python-docx"

    if extension == ".txt":
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip(), None, "plain-text"

    raise ValueError(f"Unsupported file type: {extension}")
