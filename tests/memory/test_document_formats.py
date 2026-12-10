"""Tests for PDF, DOCX, XLSX, TXT, and MD document extraction and upload."""

from __future__ import annotations

from pathlib import Path

import docx
import openpyxl
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from openjarvis.connectors.store import KnowledgeStore
from openjarvis.server import upload_router
from openjarvis.tools.storage.ingest import ingest_path, read_document

_MINIMAL_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
    b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
    b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
    b"4 0 obj << /Length 73 >> stream\n"
    b"BT /F1 12 Tf 72 720 Td (Fictional PDF Report: Solar Output 420 kWh) Tj ET\n"
    b"endstream endobj\n"
    b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
    b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n"
    b"0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n"
    b"0000000364 00000 n \n"
    b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n434\n%%EOF\n"
)


def _make_docx(path: Path) -> None:
    doc = docx.Document()
    doc.add_paragraph("Fictional Project Memo: Battery efficiency reached 94 percent.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Component"
    table.cell(0, 1).text = "Rating"
    table.cell(1, 0).text = "InverterX"
    table.cell(1, 1).text = "500W"
    doc.save(str(path))


def _make_xlsx(path: Path) -> None:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Summary"
    ws1.append(["Site", "Status", "Target"])
    ws1.append(["NorthPlant", "Active", 98.5])
    ws2 = wb.create_sheet("Inventory")
    ws2.append(["Item", "Qty"])
    ws2.append(["SensorNode", 12])
    wb.save(str(path))
    wb.close()


def test_read_pdf_docx_xlsx_txt_md(tmp_path: Path) -> None:
    pdf_p = tmp_path / "report.pdf"
    pdf_p.write_bytes(_MINIMAL_PDF)
    text, meta = read_document(pdf_p)
    assert meta.file_type == "pdf"
    assert "[Page 1]" in text
    assert "Solar Output 420 kWh" in text

    docx_p = tmp_path / "memo.docx"
    _make_docx(docx_p)
    text, meta = read_document(docx_p)
    assert meta.file_type == "docx"
    assert "Battery efficiency reached 94 percent" in text
    assert "InverterX | 500W" in text

    xlsx_p = tmp_path / "metrics.xlsx"
    _make_xlsx(xlsx_p)
    text, meta = read_document(xlsx_p)
    assert meta.file_type == "xlsx"
    assert "[Sheet: Summary]" in text
    assert "NorthPlant | Active | 98.5" in text
    assert "[Sheet: Inventory]" in text
    assert "SensorNode | 12" in text

    txt_p = tmp_path / "notes.txt"
    txt_p.write_text("Plain text note.", encoding="utf-8")
    text, meta = read_document(txt_p)
    assert meta.file_type == "text"
    assert "Plain text note." in text

    md_p = tmp_path / "guide.md"
    md_p.write_text("# Heading\nMarkdown body.", encoding="utf-8")
    text, meta = read_document(md_p)
    assert meta.file_type == "markdown"
    assert "Markdown body." in text


def test_empty_and_corrupted_documents(tmp_path: Path) -> None:
    empty_p = tmp_path / "empty.txt"
    empty_p.write_text("", encoding="utf-8")
    text, _ = read_document(empty_p)
    assert text == ""

    for name in ("bad.pdf", "bad.docx", "bad.xlsx"):
        p = tmp_path / name
        p.write_bytes(b"corrupted-content")
        with pytest.raises(ValueError):
            read_document(p)


def test_ingest_path_chunks_all_supported_formats(tmp_path: Path) -> None:
    (tmp_path / "a.pdf").write_bytes(_MINIMAL_PDF)
    _make_docx(tmp_path / "b.docx")
    _make_xlsx(tmp_path / "c.xlsx")
    (tmp_path / "d.txt").write_text("Sample text content.", encoding="utf-8")
    (tmp_path / "e.md").write_text("# Title\nSample markdown.", encoding="utf-8")

    chunks = ingest_path(tmp_path)
    sources = {Path(c.source).name for c in chunks}
    assert sources == {"a.pdf", "b.docx", "c.xlsx", "d.txt", "e.md"}


def test_upload_router_accepts_xlsx_and_rejects_corrupted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path = tmp_path / "knowledge.db"
    stores: list[KnowledgeStore] = []

    def _fake_store() -> KnowledgeStore:
        s = KnowledgeStore(db_path=db_path)
        stores.append(s)
        return s

    monkeypatch.setattr(upload_router, "_get_store", _fake_store)
    app = FastAPI()
    app.include_router(upload_router.router)
    client = TestClient(app)

    xlsx_p = tmp_path / "metrics.xlsx"
    _make_xlsx(xlsx_p)
    resp = client.post(
        "/v1/connectors/upload/ingest/files",
        files=[("files", ("metrics.xlsx", xlsx_p.read_bytes(), "application/octet-stream"))],
    )
    assert resp.status_code == 200
    assert resp.json()["chunks_added"] >= 1

    bad_resp = client.post(
        "/v1/connectors/upload/ingest/files",
        files=[("files", ("bad.exe", b"MZ", "application/octet-stream"))],
    )
    assert bad_resp.status_code == 400

    for s in stores:
        s.close()
