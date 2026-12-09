import io
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import cloudinary
import cloudinary.exceptions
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

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp"}

ALLOWED_RESUME_EXTENSIONS = {".pdf", ".docx"}
ALLOWED_RESUME_MIME_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


@dataclass
class UploadedImageAsset:
    public_id: str
    secure_url: str
    original_filename: str


UploadedLogoAsset = UploadedImageAsset


@dataclass
class UploadedResumeAsset:
    public_id: str
    original_filename: str
    file_ext: str
    byte_size: int
    version: int | str | None


def _validate_image_bytes(
    content: bytes,
    filename: str,
    content_type: str | None,
    label: str = "image",
) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise InvalidFileFormatError(f"Please upload your {label} as a PNG, JPG, or WEBP image.")

    if (
        content_type
        and content_type not in ALLOWED_IMAGE_MIME_TYPES
        and content_type != "application/octet-stream"
    ):
        raise InvalidFileFormatError("Unsupported image type. Please choose a PNG, JPG, or WEBP file.")

    if len(content) == 0:
        raise InvalidFileFormatError(f"The selected {label} file appears to be empty.")

    max_bytes = getattr(settings, "MAX_LOGO_FILE_SIZE_BYTES", 2 * 1024 * 1024)
    if len(content) > max_bytes:
        raise Works24Exception(
            message=f"{label.capitalize()} file is too large. Please keep it under {max_bytes // (1024 * 1024)} MB.",
            status_code=400,
            code="FILE_TOO_LARGE",
        )

    is_png = content.startswith(b"\x89PNG\r\n\x1a\n")
    is_jpg = content.startswith(b"\xff\xd8\xff")
    is_webp = content.startswith(b"RIFF") and content[8:12] == b"WEBP"
    if not (is_png or is_jpg or is_webp):
        raise InvalidFileFormatError(f"We couldn't read that {label}. Please upload a valid PNG, JPG, or WEBP file.")

    return ext


def _validate_pdf_or_docx_bytes(content: bytes, filename: str, content_type: str | None) -> str:
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_RESUME_EXTENSIONS:
        raise InvalidFileFormatError("Please upload your resume in PDF or DOCX format.")

    if (
        content_type
        and content_type not in ALLOWED_RESUME_MIME_TYPES
        and content_type != "application/octet-stream"
    ):
        raise InvalidFileFormatError("Unsupported file type. Please upload a PDF or DOCX resume.")

    if len(content) == 0:
        raise InvalidFileFormatError("The selected resume file appears to be empty.")

    if len(content) > settings.MAX_CV_FILE_SIZE_BYTES:
        raise Works24Exception(
            message=f"Resume file exceeds the {settings.MAX_CV_FILE_SIZE_BYTES // (1024 * 1024)} MB limit.",
            status_code=400,
            code="FILE_TOO_LARGE",
        )

    if ext == ".pdf":
        if not content.startswith(b"%PDF-"):
            raise InvalidFileFormatError("We couldn't read that PDF. Please check the file and try again.")
    elif ext == ".docx":
        if not content.startswith(b"PK\x03\x04"):
            raise InvalidFileFormatError("We couldn't read that DOCX file. Please check the file and try again.")
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                if "word/document.xml" not in zf.namelist():
                    raise InvalidFileFormatError("Invalid DOCX document structure.")
        except zipfile.BadZipFile as exc:
            raise InvalidFileFormatError("Corrupted DOCX archive. Please re-save and upload again.") from exc

    return ext


async def upload_company_logo(file: UploadFile, company_id: str) -> UploadedImageAsset:
    content = await file.read()
    ext = _validate_image_bytes(content, file.filename or "logo.png", file.content_type, label="company logo")

    unique_name = f"logo_{company_id}_{uuid4().hex}"
    folder = getattr(settings, "CLOUDINARY_LOGO_FOLDER", "works24/logos")
    try:
        result = cloudinary.uploader.upload(
            io.BytesIO(content),
            resource_type="image",
            folder=folder,
            public_id=unique_name,
            overwrite=True,
        )
    except cloudinary.exceptions.Error as exc:
        raise Works24Exception(
            message="Logo upload service rejected the request. Please verify image format and try again.",
            status_code=502,
            code="STORAGE_UPLOAD_FAILED",
        ) from exc

    return UploadedImageAsset(
        public_id=result["public_id"],
        secure_url=result["secure_url"],
        original_filename=file.filename or f"{unique_name}{ext}",
    )


def delete_company_logo(public_id: str) -> bool:
    res = cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
    return res.get("result") in {"ok", "not found"}


async def upload_candidate_photo(file: UploadFile, candidate_id: str) -> UploadedImageAsset:
    content = await file.read()
    ext = _validate_image_bytes(content, file.filename or "photo.png", file.content_type, label="profile photo")

    unique_name = f"photo_{candidate_id}_{uuid4().hex}"
    folder = getattr(settings, "CLOUDINARY_PHOTO_FOLDER", "works24/candidate-photos")
    try:
        result = cloudinary.uploader.upload(
            io.BytesIO(content),
            resource_type="image",
            folder=folder,
            public_id=unique_name,
            overwrite=True,
            transformation=[{"width": 512, "height": 512, "crop": "limit", "quality": "auto"}],
        )
    except cloudinary.exceptions.Error as exc:
        raise Works24Exception(
            message="Profile photo upload failed. Please try again in a moment.",
            status_code=502,
            code="STORAGE_UPLOAD_FAILED",
        ) from exc

    return UploadedImageAsset(
        public_id=result["public_id"],
        secure_url=result["secure_url"],
        original_filename=file.filename or f"{unique_name}{ext}",
    )


def delete_candidate_photo(public_id: str) -> bool:
    res = cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
    return res.get("result") in {"ok", "not found"}


async def upload_candidate_cv(file: UploadFile, candidate_id: str) -> UploadedResumeAsset:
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


def generate_signed_cv_url(
    public_id: str,
    expires_in_seconds: int = 900,
    file_ext: str | None = None,
) -> str:
    expires_at = int(time.time()) + expires_in_seconds
    ext = (file_ext or Path(public_id).suffix.lstrip(".") or "pdf").lower().lstrip(".")
    return cloudinary.utils.private_download_url(
        public_id,
        ext,
        resource_type="raw",
        type="private",
        expires_at=expires_at,
    )


def delete_candidate_cv(public_id: str) -> bool:
    res = cloudinary.uploader.destroy(
        public_id,
        resource_type="raw",
        type="private",
        invalidate=True,
    )
    return res.get("result") in {"ok", "not found"}


upload_resume_to_cloudinary = upload_candidate_cv
generate_signed_resume_url = generate_signed_cv_url
delete_resume_from_cloudinary = delete_candidate_cv