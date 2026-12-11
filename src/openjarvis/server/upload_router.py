"""Upload / Paste router for ingesting documents into the knowledge store."""

from __future__ import annotations

import asyncio
import io
import logging
import re
import uuid
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from openjarvis.connectors.store import KnowledgeStore
from openjarvis.core.config import DEFAULT_CONFIG_DIR
from openjarvis.tools.storage.ingest import (
    _MAX_DOCUMENT_BYTES,
    extract_docx_text,
    extract_pdf_text,
    extract_xlsx_text,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/connectors/upload", tags=["upload"])

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".xlsx"}
_PAGE_RE = re.compile(r"\[Page\s+(\d+)\]")
_SHEET_RE = re.compile(r"\[Sheet:\s*([^\]]+)\]")


def _sanitize_filename(raw_name: Optional[str]) -> str:
    """Return a safe basename without directory traversal or control chars."""
    name = (raw_name or "untitled").replace("\x00", "").strip()
    # Normalize Windows/POSIX separators before taking basename
    name = name.replace("\\", "/")
    basename = Path(name).name.strip()
    if not basename or basename in (".", ".."):
        raise HTTPException(status_code=400, detail="Invalid filename.")
    if ".." in basename:
        raise HTTPException(status_code=400, detail="Invalid filename.")
    return basename


def _extract_location_markers(text: str) -> tuple[Optional[int], Optional[str]]:
    """Extract genuine [Page N] and [Sheet: Name] markers if present."""
    page_match = _PAGE_RE.search(text)
    sheet_match = _SHEET_RE.search(text)
    page_number = int(page_match.group(1)) if page_match else None
    sheet_name = sheet_match.group(1).strip() if sheet_match else None
    return page_number, sheet_name


def _chunk_text(text: str, max_chars: int = 1000) -> List[str]:
    """Split *text* into ~max_chars pieces at paragraph boundaries."""
    paragraphs = text.split("\n\n")
    chunks: List[str] = []
    current = ""
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
        if current and len(current) + len(para) + 2 > max_chars:
            chunks.append(current.strip())
            current = para
        else:
            current = f"{current}\n\n{para}" if current else para
    if current.strip():
        chunks.append(current.strip())
    # Guard against very large paragraphs that exceed max_chars
    final: List[str] = []
    for chunk in chunks:
        while len(chunk) > max_chars:
            # Find last space within limit
            split_at = chunk.rfind(" ", 0, max_chars)
            if split_at == -1:
                split_at = max_chars
            final.append(chunk[:split_at].strip())
            chunk = chunk[split_at:].strip()
        if chunk:
            final.append(chunk)
    return final


def _extract_text_from_pdf(data: bytes) -> str:
    """Extract text from a PDF using pdfplumber or PyPDF2."""
    # Try pdfplumber first
    try:
        import pdfplumber  # type: ignore[import-untyped]

        with pdfplumber.open(io.BytesIO(data)) as pdf:
            pages = [p.extract_text() or "" for p in pdf.pages]
        return "\n\n".join(pages)
    except ImportError:
        pass

    # Fall back to PyPDF2
    try:
        from PyPDF2 import PdfReader  # type: ignore[import-untyped]

        reader = PdfReader(io.BytesIO(data))
        pages = [p.extract_text() or "" for p in reader.pages]
        return "\n\n".join(pages)
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail=(
                "PDF parsing requires pdfplumber or PyPDF2. "
                "Install one with: pip install pdfplumber"
            ),
        )


def _extract_text_from_docx(data: bytes) -> str:
    """Extract text from a .docx file using python-docx."""
    try:
        from docx import Document  # type: ignore[import-untyped]

        doc = Document(io.BytesIO(data))
        return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())
    except ImportError:
        raise HTTPException(
            status_code=500,
            detail=(
                "DOCX parsing requires python-docx. "
                "Install with: pip install python-docx"
            ),
        )


def _get_store() -> KnowledgeStore:
    """Return a KnowledgeStore pointing at the default knowledge DB."""
    db_path = DEFAULT_CONFIG_DIR / "knowledge.db"
    return KnowledgeStore(db_path=db_path)


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class PasteRequest(BaseModel):
    title: str = ""
    content: str


class IngestResponse(BaseModel):
    chunks_added: int
    source: str = "upload"


class DocumentSummary(BaseModel):
    doc_id: str
    filename: str
    title: str
    doc_type: str
    chunk_count: int
    status: str = "indexed"
    created_at: float = 0.0
    size_bytes: Optional[int] = None


class DocumentListResponse(BaseModel):
    documents: List[DocumentSummary]


class DocumentSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(5, ge=1, le=20)
    doc_id: Optional[str] = None
    generate_answer: bool = True


class DocumentSearchHit(BaseModel):
    doc_id: str
    source_document: str
    doc_type: str
    chunk_index: int
    text: str
    page_number: Optional[int] = None
    sheet_name: Optional[str] = None
    score: Optional[float] = None
    score_type: Optional[str] = None


class DocumentSearchResponse(BaseModel):
    query: str
    answer: Optional[str] = None
    answer_error: Optional[str] = None
    retrieval_method: str
    results: List[DocumentSearchHit]


class DocumentDeleteResponse(BaseModel):
    deleted: bool
    doc_id: str
    chunks_deleted: int


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/ingest", response_model=IngestResponse)
async def ingest_paste(body: PasteRequest) -> IngestResponse:
    """Ingest pasted text into the knowledge store."""
    text = body.content.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Content is empty")

    store = _get_store()
    doc_id = str(uuid.uuid4())
    chunks = _chunk_text(text)

    for idx, chunk in enumerate(chunks):
        store.store(
            chunk,
            source="upload",
            doc_type="paste",
            doc_id=doc_id,
            title=body.title or "Pasted text",
            chunk_index=idx,
        )

    logger.info("Ingested %d chunks from pasted text (doc_id=%s)", len(chunks), doc_id)
    return IngestResponse(chunks_added=len(chunks))


@router.post("/ingest/files", response_model=IngestResponse)
async def ingest_files(
    files: List[UploadFile] = File(...),
    title: Optional[str] = Form(None),
) -> IngestResponse:
    """Ingest uploaded files into the knowledge store."""
    store = _get_store()
    total_chunks = 0

    try:
        for upload in files:
            filename = _sanitize_filename(upload.filename)
            ext = ""
            if "." in filename:
                ext = "." + filename.rsplit(".", 1)[-1].lower()

            if ext not in _ALLOWED_EXTENSIONS:
                allowed = ", ".join(sorted(_ALLOWED_EXTENSIONS))
                raise HTTPException(
                    status_code=400,
                    detail=(f"Unsupported file type: {ext}. Allowed: {allowed}"),
                )

            data = await upload.read(_MAX_DOCUMENT_BYTES + 1)
            if len(data) > _MAX_DOCUMENT_BYTES:
                limit_mb = _MAX_DOCUMENT_BYTES // (1024 * 1024)
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"File '{filename}' exceeds the {limit_mb} MB size limit."
                    ),
                )

            # Parse content based on extension
            try:
                if ext in (".txt", ".md", ".csv"):
                    try:
                        text = data.decode("utf-8")
                    except UnicodeDecodeError:
                        text = data.decode("latin-1")
                elif ext == ".pdf":
                    text = extract_pdf_text(data)
                elif ext == ".docx":
                    text = extract_docx_text(data)
                elif ext == ".xlsx":
                    text = extract_xlsx_text(data)
                else:
                    continue
            except ImportError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            text = text.strip()
            if not text:
                continue

            doc_id = str(uuid.uuid4())
            doc_title = title.strip() if title and title.strip() else filename
            chunks = _chunk_text(text)

            for idx, chunk in enumerate(chunks):
                store.store(
                    chunk,
                    source="upload",
                    doc_type=ext.lstrip("."),
                    doc_id=doc_id,
                    title=doc_title,
                    chunk_index=idx,
                    metadata={
                        "filename": filename,
                        "size_bytes": len(data),
                    },
                )

            total_chunks += len(chunks)
            logger.info(
                "Ingested %d chunks from file %s (doc_id=%s)",
                len(chunks),
                filename,
                doc_id,
            )
    finally:
        store.close()

    return IngestResponse(chunks_added=total_chunks)


@router.get("/documents", response_model=DocumentListResponse)
async def list_documents() -> DocumentListResponse:
    """List all uploaded documents currently indexed in KnowledgeStore."""
    store = _get_store()
    try:
        rows = store.list_documents(source="upload")
    finally:
        store.close()

    documents: List[DocumentSummary] = []
    for row in rows:
        meta = row.get("metadata") or {}
        filename = meta.get("filename") or row.get("title") or "untitled"
        size_bytes = meta.get("size_bytes")
        documents.append(
            DocumentSummary(
                doc_id=row["doc_id"],
                filename=str(filename),
                title=row.get("title") or str(filename),
                doc_type=row.get("doc_type") or "unknown",
                chunk_count=int(row.get("chunk_count") or 0),
                status="indexed" if int(row.get("chunk_count") or 0) > 0 else "empty",
                created_at=float(row.get("created_at") or 0.0),
                size_bytes=int(size_bytes) if isinstance(size_bytes, int) else None,
            )
        )
    return DocumentListResponse(documents=documents)


@router.delete("/documents/{doc_id}", response_model=DocumentDeleteResponse)
async def delete_document(doc_id: str) -> DocumentDeleteResponse:
    """Delete a single uploaded document and all its associated chunks."""
    if not doc_id or not doc_id.strip():
        raise HTTPException(status_code=400, detail="Document ID is required.")
    store = _get_store()
    try:
        deleted_count = store.delete_document(doc_id.strip(), source="upload")
    finally:
        store.close()

    if deleted_count == 0:
        raise HTTPException(
            status_code=404,
            detail=f"Document '{doc_id}' not found.",
        )

    logger.info("Deleted document %s (%d chunks)", doc_id, deleted_count)
    return DocumentDeleteResponse(
        deleted=True,
        doc_id=doc_id.strip(),
        chunks_deleted=deleted_count,
    )


def _search_dense(
    query: str,
    chunks: List[dict],
    top_k: int,
) -> Optional[List[DocumentSearchHit]]:
    """Run local DenseMemory + OllamaEmbedder search over uploaded chunks."""
    if not chunks:
        return []
    try:
        from openjarvis.tools.storage.dense import DenseMemory
        from openjarvis.tools.storage.embeddings import OllamaEmbedder

        embedder = OllamaEmbedder(
            model="nomic-embed-text:latest",
            base_url="http://127.0.0.1:11434",
            timeout_s=15.0,
        )
        dense = DenseMemory(embedder=embedder)
        contents: List[str] = []
        metadatas: List[dict] = []
        for ch in chunks:
            meta = dict(ch.get("metadata") or {})
            meta.update(
                {
                    "upload_doc_id": ch["doc_id"],
                    "title": ch.get("title") or "",
                    "doc_type": ch.get("doc_type") or "",
                    "chunk_index": ch.get("chunk_index", 0),
                }
            )
            contents.append(ch["content"])
            metadatas.append(meta)
        dense.store_many(contents, metadatas=metadatas)
        results = dense.retrieve(query, top_k=top_k)
        hits: List[DocumentSearchHit] = []
        for r in results:
            meta = r.metadata or {}
            page_num, sheet_name = _extract_location_markers(r.content)
            src_doc = (
                meta.get("filename")
                or meta.get("title")
                or "untitled"
            )
            hits.append(
                DocumentSearchHit(
                    doc_id=str(meta.get("upload_doc_id") or meta.get("doc_id") or ""),
                    source_document=str(src_doc),
                    doc_type=str(meta.get("doc_type") or ""),
                    chunk_index=int(meta.get("chunk_index") or 0),
                    text=r.content,
                    page_number=page_num,
                    sheet_name=sheet_name,
                    score=round(float(r.score), 4),
                    score_type="dense",
                )
            )
        return hits
    except Exception as exc:
        logger.debug("Dense document search unavailable, falling back to FTS5: %s", exc)
        return None


@router.post("/search", response_model=DocumentSearchResponse)
async def search_documents(
    body: DocumentSearchRequest,
    request: Request,
) -> DocumentSearchResponse:
    """Search indexed uploaded documents and optionally generate a grounded answer."""
    query = body.query.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Search query cannot be empty.")

    store = _get_store()
    try:
        chunks = store.get_chunks(source="upload", doc_id=body.doc_id)
        if not chunks:
            return DocumentSearchResponse(
                query=query,
                answer="No indexed documents found.",
                retrieval_method="none",
                results=[],
            )

        hits = await asyncio.to_thread(_search_dense, query, chunks, body.top_k)
        retrieval_method = "dense"
        if hits is None:
            retrieval_method = "bm25"
            fts_results = store.retrieve(query, top_k=body.top_k, source="upload")
            hits = []
            for r in fts_results:
                meta = r.metadata or {}
                if body.doc_id and meta.get("doc_id") != body.doc_id:
                    continue
                page_num, sheet_name = _extract_location_markers(r.content)
                src_doc = (
                    meta.get("filename")
                    or meta.get("title")
                    or "untitled"
                )
                hits.append(
                    DocumentSearchHit(
                        doc_id=str(meta.get("doc_id") or ""),
                        source_document=str(src_doc),
                        doc_type=str(meta.get("doc_type") or ""),
                        chunk_index=int(meta.get("chunk_index") or 0),
                        text=r.content,
                        page_number=page_num,
                        sheet_name=sheet_name,
                        score=round(float(r.score), 4),
                        score_type="bm25",
                    )
                )
    finally:
        store.close()

    if not hits:
        return DocumentSearchResponse(
            query=query,
            answer="No matching passages found in indexed documents.",
            retrieval_method=retrieval_method,
            results=[],
        )

    answer: Optional[str] = None
    answer_error: Optional[str] = None
    if body.generate_answer:
        engine = getattr(request.app.state, "engine", None)
        model = getattr(request.app.state, "model", "") or ""
        if engine is not None:
            context_blocks = []
            for idx, h in enumerate(hits, 1):
                loc_parts = [h.source_document]
                if h.page_number is not None:
                    loc_parts.append(f"Page {h.page_number}")
                if h.sheet_name is not None:
                    loc_parts.append(f"Sheet: {h.sheet_name}")
                loc = ", ".join(loc_parts)
                context_blocks.append(f"[{idx}] ({loc})\n{h.text}")
            context_text = "\n\n".join(context_blocks)
            from openjarvis.core.types import Message, Role

            messages = [
                Message(
                    role=Role.SYSTEM,
                    content=(
                        "Answer the user's question using ONLY the provided document excerpts. "
                        "Cite the source document name (and page or sheet if shown). "
                        "If the answer is not in the excerpts, say so clearly."
                    ),
                ),
                Message(
                    role=Role.USER,
                    content=f"Document Excerpts:\n{context_text}\n\nQuestion: {query}",
                ),
            ]
            try:
                gen_result = await asyncio.to_thread(
                    engine.generate,
                    messages,
                    model=model,
                    temperature=0.2,
                    max_tokens=1024,
                )
                answer = (gen_result.get("content") or "").strip() or None
            except Exception as exc:
                logger.warning("Document Q&A answer generation failed: %s", exc)
                answer_error = str(exc)
        else:
            answer_error = "Local LLM engine is not configured."

    return DocumentSearchResponse(
        query=query,
        answer=answer,
        answer_error=answer_error,
        retrieval_method=retrieval_method,
        results=hits,
    )
