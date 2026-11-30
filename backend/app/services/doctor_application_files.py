"""Private PDF validation and storage for doctor applications."""

import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PdfReadError
from starlette.datastructures import UploadFile

MAX_DOCUMENT_SIZE = 10 * 1024 * 1024
MAX_DOCUMENT_PAGES = 100
DOCUMENT_TYPES = frozenset({"resume", "qualification", "registration"})
UPLOAD_ROOT = (
    Path(__file__).resolve().parents[2]
    / "private_uploads"
    / "doctor_applications"
)
_STORAGE_NAME_RE = re.compile(r"^[0-9a-f]{32}\.pdf$")


@dataclass(frozen=True)
class StoredDocument:
    document_type: str
    storage_filename: str
    mime_type: str
    size_bytes: int
    sha256: str


async def store_pdf_upload(upload: UploadFile, document_type: str) -> StoredDocument:
    """Validate a PDF upload and persist it under a random private filename."""
    if document_type not in DOCUMENT_TYPES:
        raise ValueError("Unsupported document type")

    content_type = (upload.content_type or "").split(";", 1)[0].strip().lower()
    if content_type != "application/pdf":
        raise ValueError("Documents must use the application/pdf MIME type")

    if Path(upload.filename or "").suffix.lower() != ".pdf":
        raise ValueError("Documents must have a .pdf extension")

    content = await upload.read(MAX_DOCUMENT_SIZE + 1)
    if len(content) > MAX_DOCUMENT_SIZE:
        raise ValueError("Document exceeds the 10 MiB size limit")

    if not re.match(rb"^%PDF-[0-9]\.[0-9]", content):
        raise ValueError("Document does not have a valid PDF signature")
    if b"%%EOF" not in content[-4096:]:
        raise ValueError("Document is not a complete PDF")

    try:
        reader = PdfReader(BytesIO(content), strict=True)
        is_encrypted = reader.is_encrypted
        page_count = 0 if is_encrypted else len(reader.pages)
    except (PdfReadError, OSError, ValueError):
        raise ValueError("Document content is not a valid PDF") from None

    if is_encrypted:
        raise ValueError("Encrypted PDFs are not accepted")
    if page_count < 1 or page_count > MAX_DOCUMENT_PAGES:
        raise ValueError("PDF must contain between 1 and 100 pages")

    storage_filename = f"{uuid.uuid4().hex}.pdf"
    root = UPLOAD_ROOT.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(root, 0o700)
    path = (root / storage_filename).resolve()
    if path.parent != root or not _STORAGE_NAME_RE.fullmatch(path.name):
        raise ValueError("Invalid private document storage path")

    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )
    complete = False
    try:
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
        complete = True
    finally:
        if not complete:
            path.unlink(missing_ok=True)

    return StoredDocument(
        document_type=document_type,
        storage_filename=storage_filename,
        mime_type="application/pdf",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


def resolve_stored_document(storage_filename: str) -> Path:
    """Resolve a generated storage name, rejecting non-generated paths."""
    if not _STORAGE_NAME_RE.fullmatch(storage_filename):
        raise ValueError("Invalid private document reference")

    root = UPLOAD_ROOT.resolve()
    path = (root / storage_filename).resolve()
    if path.parent != root:
        raise ValueError("Invalid private document reference")
    return path


def remove_stored_document(storage_filename: str) -> None:
    """Remove a generated document after its database transaction fails."""
    path = resolve_stored_document(storage_filename)
    path.unlink(missing_ok=True)
