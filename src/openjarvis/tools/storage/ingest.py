"""Document ingestion — file reading, type detection, directory walking."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, List, Optional, Tuple, Union

from openjarvis.tools.storage.chunking import Chunk, ChunkConfig, chunk_text

_MAX_DOCUMENT_BYTES = 50 * 1024 * 1024  # 50 MB safety cap

# Directories to skip when walking a tree
_SKIP_DIRS = frozenset(
    {
        "__pycache__",
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        ".tox",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "__pypackages__",
        ".eggs",
        "*.egg-info",
    }
)

# Extension -> file-type mapping
_CODE_EXTS = frozenset(
    {
        ".py",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".rs",
        ".go",
        ".java",
        ".c",
        ".cpp",
        ".h",
        ".hpp",
        ".rb",
        ".sh",
        ".bash",
        ".zsh",
        ".lua",
        ".swift",
        ".kt",
        ".scala",
        ".cs",
        ".r",
        ".sql",
        ".yaml",
        ".yml",
        ".toml",
        ".json",
        ".xml",
        ".html",
        ".css",
    }
)


@dataclass(slots=True)
class DocumentMeta:
    """Metadata about an ingested document."""

    path: str
    file_type: str
    size_bytes: int
    line_count: int


def detect_file_type(path: Path) -> str:
    """Map a file extension to one of: text, markdown, pdf, docx, xlsx, code."""
    suffix = path.suffix.lower()
    if suffix in {".md", ".markdown", ".mdx"}:
        return "markdown"
    if suffix == ".pdf":
        return "pdf"
    if suffix == ".docx":
        return "docx"
    if suffix in {".xlsx", ".xlsm"}:
        return "xlsx"
    if suffix in _CODE_EXTS:
        return "code"
    return "text"


def read_document(path: Path) -> Tuple[str, DocumentMeta]:
    """Read a file and return ``(text, metadata)``.

    Raises
    ------
    ImportError
        If the required parser (``pdfplumber``, ``python-docx``, ``openpyxl``)
        is not installed.
    FileNotFoundError
        If *path* does not exist.
    ValueError
        If the file exceeds size limits or is corrupted/password-protected.
    """
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")

    size_bytes = path.stat().st_size
    if size_bytes > _MAX_DOCUMENT_BYTES:
        raise ValueError(
            f"Document '{path.name}' ({size_bytes} bytes) exceeds "
            f"the {_MAX_DOCUMENT_BYTES // (1024 * 1024)} MB safety limit."
        )

    ftype = detect_file_type(path)

    if size_bytes == 0:
        text = ""
    elif ftype == "pdf":
        text = extract_pdf_text(path)
    elif ftype == "docx":
        text = extract_docx_text(path)
    elif ftype == "xlsx":
        text = extract_xlsx_text(path)
    else:
        text = _read_text(path)

    line_count = text.count("\n") + 1 if text else 0
    meta = DocumentMeta(
        path=str(path),
        file_type=ftype,
        size_bytes=size_bytes,
        line_count=line_count,
    )
    return text, meta


def _read_text(path: Path) -> str:
    """Read a text file with UTF-8, falling back to latin-1."""
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def extract_pdf_text(source: Union[Path, bytes, BinaryIO]) -> str:
    """Extract text with page headers from a PDF via ``pdfplumber``."""
    try:
        import pdfplumber
    except ImportError:
        raise ImportError(
            "PDF support requires pdfplumber. "
            "Install it with: uv pip install pdfplumber"
        ) from None

    target: Union[Path, BinaryIO] = (
        io.BytesIO(source) if isinstance(source, bytes) else source
    )
    pages: List[str] = []
    try:
        with pdfplumber.open(target) as pdf:
            for idx, page in enumerate(pdf.pages, start=1):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(f"[Page {idx}]\n{text}")
    except Exception as exc:
        raise ValueError(
            f"Failed to read PDF (corrupted or password-protected): {exc}"
        ) from exc
    return "\n\n".join(pages)


def extract_docx_text(source: Union[Path, bytes, BinaryIO]) -> str:
    """Extract paragraphs and tables from a Word ``.docx`` via ``python-docx``."""
    try:
        from docx import Document
    except ImportError:
        raise ImportError(
            "DOCX support requires python-docx. "
            "Install it with: uv pip install python-docx"
        ) from None

    target: Union[str, BinaryIO] = (
        str(source)
        if isinstance(source, Path)
        else (io.BytesIO(source) if isinstance(source, bytes) else source)
    )
    parts: List[str] = []
    try:
        doc = Document(target)
        for para in doc.paragraphs:
            txt = para.text.strip()
            if txt:
                parts.append(txt)
        for t_idx, table in enumerate(doc.tables, start=1):
            rows_out: List[str] = []
            for row in table.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    rows_out.append(" | ".join(cells))
            if rows_out:
                parts.append(f"[Table {t_idx}]\n" + "\n".join(rows_out))
    except Exception as exc:
        raise ValueError(
            f"Failed to read DOCX (corrupted or password-protected): {exc}"
        ) from exc
    return "\n\n".join(parts)


def extract_xlsx_text(source: Union[Path, bytes, BinaryIO]) -> str:
    """Extract sheet names, rows, and cell values from an Excel ``.xlsx`` via ``openpyxl``."""
    try:
        import openpyxl
    except ImportError:
        raise ImportError(
            "XLSX support requires openpyxl. "
            "Install it with: uv pip install openpyxl"
        ) from None

    target: Union[Path, BinaryIO] = (
        io.BytesIO(source) if isinstance(source, bytes) else source
    )
    sheets_out: List[str] = []
    wb: Any = None
    try:
        wb = openpyxl.load_workbook(target, read_only=True, data_only=True)
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            rows_out: List[str] = []
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v).strip() for v in row]
                if any(cells):
                    rows_out.append(" | ".join(cells))
            if rows_out:
                sheets_out.append(f"[Sheet: {sheet_name}]\n" + "\n".join(rows_out))
    except Exception as exc:
        raise ValueError(
            f"Failed to read XLSX (corrupted or password-protected): {exc}"
        ) from exc
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:
                pass
    return "\n\n".join(sheets_out)


def _should_skip_dir(name: str) -> bool:
    """Return True if directory *name* should be skipped."""
    if name.startswith("."):
        return True
    if name in _SKIP_DIRS:
        return True
    if name.endswith(".egg-info"):
        return True
    return False


def ingest_path(
    path: Path,
    *,
    config: Optional[ChunkConfig] = None,
) -> List[Chunk]:
    """Ingest a file or directory into chunks.

    If *path* is a file, reads and chunks it.
    If *path* is a directory, recursively walks it (skipping hidden and
    common non-content directories) and chunks each file.
    """
    if not path.exists():
        raise FileNotFoundError(f"Path not found: {path}")

    if path.is_file():
        text, _meta = read_document(path)
        return chunk_text(text, source=str(path), config=config)

    # Directory: recursive walk
    all_chunks: List[Chunk] = []
    for child in sorted(path.rglob("*")):
        # Skip directories themselves — rglob yields files too
        if child.is_dir():
            continue

        # Check if any parent directory should be skipped
        rel = child.relative_to(path)
        skip = False
        for part in rel.parts[:-1]:
            if _should_skip_dir(part):
                skip = True
                break
        if skip:
            continue

        # Skip hidden files
        if child.name.startswith("."):
            continue

        # Skip sensitive files (secrets, credentials, keys)
        from openjarvis.security.file_policy import is_sensitive_file

        if is_sensitive_file(child):
            continue

        # Skip binary-looking files
        if child.suffix.lower() in {
            ".png",
            ".jpg",
            ".jpeg",
            ".gif",
            ".bmp",
            ".ico",
            ".mp3",
            ".mp4",
            ".wav",
            ".avi",
            ".mov",
            ".zip",
            ".tar",
            ".gz",
            ".bz2",
            ".7z",
            ".exe",
            ".dll",
            ".so",
            ".dylib",
            ".o",
            ".pyc",
            ".pyo",
            ".class",
            ".wasm",
        }:
            continue

        try:
            text, _meta = read_document(child)
            chunks = chunk_text(text, source=str(child), config=config)
            all_chunks.extend(chunks)
        except (ImportError, OSError, ValueError):
            # Skip unreadable, corrupted, or oversized files
            continue

    return all_chunks


__all__ = [
    "DocumentMeta",
    "detect_file_type",
    "extract_docx_text",
    "extract_pdf_text",
    "extract_xlsx_text",
    "ingest_path",
    "read_document",
]
