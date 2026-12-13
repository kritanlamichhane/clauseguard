import os
import mimetypes
from typing import Any, Dict, List, Optional, Tuple
import httpx

from backend.core.config import (
    DOCULATTICE_API_KEY,
    DOCULATTICE_TIMEOUT,
    DOCULATTICE_URL,
    USE_DOCULATTICE,
)
from backend.pipeline.segmenter import segment_into_clauses

# DocuLattice YOLO11 layout labels to exclude from contract clause text
_IGNORED_LABELS = {"Page-header", "Page-footer", "Picture"}
_HEADER_LABELS = {"Section-header", "Title"}


def _build_headers() -> Dict[str, str]:
    if DOCULATTICE_API_KEY:
        return {"X-API-Key": DOCULATTICE_API_KEY}
    return {}


def check_doculattice_health(timeout: float = 2.0) -> Dict[str, Any]:
    """Checks whether the configured DocuLattice service is reachable and ready."""
    if not USE_DOCULATTICE:
        return {"enabled": False, "reachable": False, "url": DOCULATTICE_URL}

    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(f"{DOCULATTICE_URL}/health", headers=_build_headers())
            if resp.status_code == 200:
                payload = resp.json()
                return {
                    "enabled": True,
                    "reachable": True,
                    "url": DOCULATTICE_URL,
                    "details": payload,
                }
            return {
                "enabled": True,
                "reachable": False,
                "url": DOCULATTICE_URL,
                "status_code": resp.status_code,
            }
    except Exception as exc:
        return {
            "enabled": True,
            "reachable": False,
            "url": DOCULATTICE_URL,
            "error": str(exc),
        }


def parse_with_doculattice(file_path: str) -> Optional[Dict[str, Any]]:
    """
    Sends a PDF or image file to DocuLattice's /api/v1/parse endpoint.
    Returns the parsed DocumentSchema dict, or None if disabled/unreachable/failed.
    """
    if not USE_DOCULATTICE:
        return None

    filename = os.path.basename(file_path)
    mime_type, _ = mimetypes.guess_type(filename)
    mime_type = mime_type or "application/octet-stream"

    try:
        with open(file_path, "rb") as f:
            files = {"file": (filename, f, mime_type)}
            with httpx.Client(timeout=DOCULATTICE_TIMEOUT) as client:
                resp = client.post(
                    f"{DOCULATTICE_URL}/api/v1/parse",
                    files=files,
                    headers=_build_headers(),
                )
        if resp.status_code == 200:
            return resp.json()
        print(
            f"[WARNING] doculattice_client.py: DocuLattice returned HTTP {resp.status_code}: {resp.text[:200]}"
        )
        return None
    except Exception as exc:
        print(f"[WARNING] doculattice_client.py: DocuLattice unavailable ({exc}); falling back if possible.")
        return None


def doculattice_schema_to_clauses(
    schema: Dict[str, Any],
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Converts a DocuLattice DocumentSchema dict into:
      1. Clean full_text (excluding Page-header / Page-footer blocks) for NER.
      2. A reading-ordered list of clause dicts with layout metadata:
         {text, page_num, bbox_norm, block_label, is_table}.
    """
    pages = sorted(schema.get("pages", []), key=lambda p: p.get("page_num", 0))
    clauses: List[Dict[str, Any]] = []
    full_text_parts: List[str] = []

    current_header: Optional[str] = None
    current_header_meta: Optional[Dict[str, Any]] = None
    current_body_parts: List[str] = []

    def _flush_group():
        nonlocal current_header, current_header_meta, current_body_parts
        parts = []
        if current_header:
            parts.append(current_header)
        parts.extend(current_body_parts)
        combined = "\n".join(p for p in parts if p).strip()
        if combined:
            meta = current_header_meta or {}
            # If an unheaded body block is very large and contains numbered clauses, split it
            if not current_header and len(combined) > 800:
                sub_clauses = segment_into_clauses(combined)
                for sub in sub_clauses:
                    if sub.strip():
                        clauses.append(
                            {
                                "text": sub.strip(),
                                "page_num": meta.get("page_num"),
                                "bbox_norm": meta.get("bbox_norm"),
                                "block_label": meta.get("block_label", "Text"),
                                "is_table": False,
                            }
                        )
            else:
                clauses.append(
                    {
                        "text": combined,
                        "page_num": meta.get("page_num"),
                        "bbox_norm": meta.get("bbox_norm"),
                        "block_label": meta.get("block_label", "Text"),
                        "is_table": False,
                    }
                )
        current_header = None
        current_header_meta = None
        current_body_parts = []

    for page in pages:
        page_num = page.get("page_num")
        blocks = sorted(page.get("blocks", []), key=lambda b: b.get("block_id", 0))

        for block in blocks:
            label = block.get("label", "Text")
            if label in _IGNORED_LABELS:
                continue

            if label == "Table":
                _flush_group()
                table_content = (block.get("markdown") or block.get("text") or "").strip()
                if table_content:
                    full_text_parts.append(table_content)
                    clauses.append(
                        {
                            "text": f"[Table]\n{table_content}",
                            "page_num": page_num,
                            "bbox_norm": block.get("bbox_norm"),
                            "block_label": "Table",
                            "is_table": True,
                        }
                    )
                continue

            text = (block.get("text") or block.get("markdown") or "").strip()
            if not text:
                continue

            full_text_parts.append(text)

            if label in _HEADER_LABELS:
                _flush_group()
                current_header = text
                current_header_meta = {
                    "page_num": page_num,
                    "bbox_norm": block.get("bbox_norm"),
                    "block_label": label,
                }
            else:
                if current_header_meta is None:
                    current_header_meta = {
                        "page_num": page_num,
                        "bbox_norm": block.get("bbox_norm"),
                        "block_label": label,
                    }
                current_body_parts.append(text)

    _flush_group()
    full_text = "\n\n".join(full_text_parts).strip()
    return full_text, clauses
