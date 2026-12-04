import io
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import cloudinary
import cloudinary.uploader
import cloudinary.utils
from fastapi import UploadFile

from app.core.config import settings
from app.core.exceptions import InvalidFileFormatError, Works24Exception

cloudinary.config(
    cloud_name=settings.CLOUDINARY_CLOUD_NAME,
    api_key=settings.CLOUDINARY_API_KEY,
    api_secret=settings.CLOUDINARY_API_SECRET,
    secure=True,
)

ALLOWED_LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg"}
ALLOWED_LOGO_MIME_TYPES = {"image/png", "image/jpeg"}

ALLOWED_RESUME_EXTENSIONS = {".pdf", ".docx"}
ALLOWED_RESUME_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@dataclass
class UploadedLogoAsset:
    public_id: str
    secure_url: str
    original_filename: str


@dataclass
class UploadedResumeAsset:
    public_id: str
    original_filename: str
    file_ext: str
    byte_size: int
    version: int | str | None


def _validate_logo_bytes(content: bytes, filename: str, content_type: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_LOGO_EXTENSIONS:
        raise InvalidFileFormatError("Invalid logo format. Only PNG or JPG images are accepted.")

    if content_type and content_type not in ALLOWED_LOGO_MIME_TYPES:
        raise InvalidFileFormatError("Unsupported MIME type. Only PNG or JPG images are accepted.")

    if len(content) == 0:
        raise InvalidFileFormatError("Uploaded logo file is empty.")

    if len(content) > settings.MAX_LOGO_FILE_SIZE_BYTES:
        raise Works24Exception(
            message=f"Logo file exceeds maximum size of {settings.MAX_LOGO_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
            code="FILE_TOO_LARGE",
        )

    is_png = content.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpg = content.startswith(b"\xff\xd8\xff")
    if not (is_png or is_jpg):
        raise InvalidFileFormatError("Corrupted or invalid PNG/JPG image file.")

    return ext


def _validate_pdf_or_docx_bytes(content: bytes, filename: str, content_type: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise InvalidFileFormatError("Invalid file extension. Upload a PDF or DOCX resume.")

    if (
        content_type
        and content_type not in ALLOWED_RESUME_MIME_TYPES
        and content_type != "application/octet-stream"
    ):
        raise InvalidFileFormatError("Unsupported MIME type. Upload a PDF or DOCX resume.")

    if len(content) == 0:
        raise InvalidFileFormatError("Uploaded file is empty.")

    if len(content) > settings.MAX_CV_FILE_SIZE_BYTES:
        raise Works24Exception(
            message=f"File exceeds maximum allowed size of {settings.MAX_CV_FILE_SIZE_BYTES // (1024 * 1024)} MB.",
            code="FILE_TOO_LARGE",
        )

    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise InvalidFileFormatError("Corrupted or invalid PDF file.")
    elif ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise InvalidFileFormatError("Corrupted or invalid DOCX file.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise InvalidFileFormatError("Invalid DOCX structure.")
        except zipfile.BadZipFile as exc:
            raise InvalidFileFormatError("Invalid DOCX archive.") from exc

    return ext


async def upload_company_logo(file: UploadFile, company_id: str) -> UploadedLogoAsset:
    """Validates strictly PNG or JPG magic bytes and uploads organisation logo to Cloudinary."""
    content = await file.read()
    ext = _validate_logo_bytes(content, file.filename or "logo", file.content_type)

    unique_name = f"logo_{company_id}_{uuid4().hex}"
    result = cloudinary.uploader.upload(
        io.BytesIO(content),
        resource_type="image",
        folder=settings.CLOUDINARY_LOGO_FOLDER,
        public_id=unique_name,
        overwrite=True,
    )

    return UploadedLogoAsset(
        public_id=result["public_id"],
        secure_url=result["secure_url"],
        original_filename=file.filename or f"{unique_name}{ext}",
    )


def delete_company_logo(public_id: str) -> bool:
    """Removes a saved organisation logo from Cloudinary."""
    res = cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
    return res.get("result") in {"ok", "not found"}


async def upload_candidate_cv(file: UploadFile, candidate_id: str) -> UploadedResumeAsset:
    """Validates strictly PDF or DOCX magic bytes and uploads CV privately to Cloudinary."""
    content = await file.read()
    ext = _validate_pdf_or_docx_bytes(content, file.filename or "resume", file.content_type)

    unique_name = f"cv_{candidate_id}_{uuid4().hex}"
    result = cloudinary.uploader.upload(
        io.BytesIO(content),
        resource_type="raw",
        type="private",
        format=ext.lstrip("."),
        folder=settings.CLOUDINARY_CV_FOLDER,
        public_id=unique_name,
        overwrite=False,
    )

    return UploadedResumeAsset(
        public_id=result["public_id"],
        original_filename=file.filename or f"{unique_name}{ext}",
        file_ext=ext.lstrip("."),
        byte_size=len(content),
        version=result.get("version"),
    )


def generate_signed_cv_url(public_id: str, expires_in_seconds: int = 900) -> str:
    """Generates a time-limited signed download URL for private raw PDF/DOCX files."""
    expires_at = int(time.time()) + expires_in_seconds
    ext = Path(public_id).suffix.lstrip(".") or "pdf"
    return cloudinary.utils.private_download_url(
        public_id,
        ext,
        resource_type="raw",
        type="private",
        expires_at=expires_at,
    )


def delete_candidate_cv(public_id: str) -> bool:
    """Deletes a private resume from Cloudinary when the candidate clicks Remove CV."""
    res = cloudinary.uploader.destroy(
        public_id,
        resource_type="raw",
        type="private",
        invalidate=True,
    )
    return res.get("result") in {"ok", "not found"}


# Backward-compatible aliases used across Candidate & Governance services
upload_resume_to_cloudinary = upload_candidate_cv
generate_signed_resume_url = generate_signed_cv_url
delete_resume_from_cloudinary = delete_candidate_cv