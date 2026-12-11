"""Tests for Document Manager API endpoints in upload_router.py."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace

import docx
import openpyxl
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors.store import KnowledgeStore
from openjarvis.server import upload_router


def _make_pdf_bytes(text: str) -> bytes:
    """Create a minimal valid single-page PDF with embedded text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1"))
    for off in offsets:
        out.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    out.extend(
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(out)


def _make_docx_bytes(paragraph: str) -> bytes:
    doc = docx.Document()
    doc.add_paragraph(paragraph)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _make_xlsx_bytes(sheet_name: str, row: list[object]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet_name
    ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_client(tmp_path: Path, monkeypatch) -> TestClient:
    db_path = tmp_path / "knowledge.db"
    monkeypatch.setattr(
        upload_router,
        "_get_store",
        lambda: KnowledgeStore(db_path=db_path),
    )

    class _FakeEngine:
        def generate(self, messages, **kwargs):
            return {"content": "Synthetic grounded answer citing source."}

    app = FastAPI()
    app.state.engine = _FakeEngine()
    app.state.model = "qwen3.5:2b"
    app.include_router(upload_router.router)
    return TestClient(app)


def test_document_upload_list_search_and_delete(tmp_path: Path, monkeypatch) -> None:
    client = _build_client(tmp_path, monkeypatch)
    # Force deterministic BM25 fallback so unit test doesn't depend on Ollama
    monkeypatch.setattr(upload_router, "_search_dense", lambda *args, **kwargs: None)

    pdf_bytes = _make_pdf_bytes("Solar Output 420 kWh")
    docx_bytes = _make_docx_bytes("InverterX rating is 500W")
    xlsx_bytes = _make_xlsx_bytes("Inventory", ["SensorNode", 12])

    files = [
        ("files", ("../../evil/path/report.pdf", pdf_bytes, "application/pdf")),
        ("files", ("memo.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
        ("files", ("metrics.xlsx", xlsx_bytes, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ("files", ("notes.txt", b"Plain text synthetic note about batteries", "text/plain")),
        ("files", ("guide.md", b"# Guide\nMarkdown maintenance checklist", "text/markdown")),
    ]
    res = client.post("/v1/connectors/upload/ingest/files", files=files)
    assert res.status_code == 200
    assert res.json()["chunks_added"] == 5

    # List documents & verify path traversal was stripped
    list_res = client.get("/v1/connectors/upload/documents")
    assert list_res.status_code == 200
    docs = list_res.json()["documents"]
    assert len(docs) == 5
    filenames = {d["filename"]: d for d in docs}
    assert "report.pdf" in filenames
    assert "../../evil/path/report.pdf" not in filenames
    assert filenames["report.pdf"]["doc_type"] == "pdf"
    assert filenames["report.pdf"]["status"] == "indexed"

    # Search PDF -> page_number=1
    pdf_search = client.post(
        "/v1/connectors/upload/search",
        json={"query": "Solar Output", "top_k": 3},
    )
    assert pdf_search.status_code == 200
    pdf_data = pdf_search.json()
    assert pdf_data["answer"]
    assert pdf_data["results"][0]["source_document"] == "report.pdf"
    assert pdf_data["results"][0]["page_number"] == 1
    assert pdf_data["results"][0]["score"] is not None

    # Search XLSX -> sheet_name="Inventory"
    xlsx_search = client.post(
        "/v1/connectors/upload/search",
        json={"query": "SensorNode", "top_k": 3},
    )
    assert xlsx_search.status_code == 200
    xlsx_data = xlsx_search.json()
    assert xlsx_data["results"][0]["source_document"] == "metrics.xlsx"
    assert xlsx_data["results"][0]["sheet_name"] == "Inventory"

    # Delete a single document
    target_id = filenames["memo.docx"]["doc_id"]
    del_res = client.delete(f"/v1/connectors/upload/documents/{target_id}")
    assert del_res.status_code == 200
    assert del_res.json()["deleted"] is True
    assert del_res.json()["chunks_deleted"] == 1

    # Verify it's gone and 404 on repeat delete
    assert client.delete(f"/v1/connectors/upload/documents/{target_id}").status_code == 404
    after_docs = client.get("/v1/connectors/upload/documents").json()["documents"]
    assert len(after_docs) == 4


def test_upload_rejects_invalid_and_oversized_files(tmp_path: Path, monkeypatch) -> None:
    client = _build_client(tmp_path, monkeypatch)

    bad_ext = client.post(
        "/v1/connectors/upload/ingest/files",
        files=[("files", ("bad.exe", b"MZ", "application/octet-stream"))],
    )
    assert bad_ext.status_code == 400
    assert "Unsupported file type" in bad_ext.json()["detail"]

    monkeypatch.setattr(upload_router, "_MAX_DOCUMENT_BYTES", 10)
    too_big = client.post(
        "/v1/connectors/upload/ingest/files",
        files=[("files", ("big.txt", b"0123456789abcdef", "text/plain"))],
    )
    assert too_big.status_code == 413
    assert "size limit" in too_big.json()["detail"]
