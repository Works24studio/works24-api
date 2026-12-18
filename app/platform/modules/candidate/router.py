from fastapi import APIRouter, Body, Depends, File, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.candidate.schemas import (
    CandidateProfileDownloadCvRequest,
    CandidateProfileDraftRequest,
    CandidateProfileSubmitRequest,
)
from app.platform.modules.candidate.service import CandidateService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/candidate", tags=["Candidate Job Seeker Profile"])


@router.get("/form-options", status_code=status.HTTP_200_OK)
async def get_candidate_form_options():
    return CandidateService.get_form_options()


@router.get("/profile", status_code=status.HTTP_200_OK)
async def get_my_candidate_profile(
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.get_my_profile(db=db, user=current_user)


@router.put("/profile/draft", status_code=status.HTTP_200_OK)
async def save_candidate_profile_draft(
    payload: CandidateProfileDraftRequest,
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.save_draft(
        db=db, user=current_user, payload=payload
    )


@router.put("/profile", status_code=status.HTTP_200_OK)
async def create_or_update_candidate_profile(
    payload: CandidateProfileSubmitRequest,
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.submit_profile(
        db=db, user=current_user, payload=payload
    )


@router.post("/profile/download-cv", status_code=status.HTTP_200_OK)
async def download_candidate_profile_cv(
    payload: CandidateProfileDownloadCvRequest | None = Body(default=None),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_READ)
    ),
    db: AsyncSession = Depends(get_db),
):
    pdf_bytes, filename = await CandidateService.download_profile_cv(
        db=db, user=current_user, payload=payload
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/photo", status_code=status.HTTP_200_OK)
async def upload_or_replace_candidate_photo(
    file: UploadFile = File(...),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.upload_or_replace_photo(
        db=db, user=current_user, file=file
    )


@router.delete("/photo", status_code=status.HTTP_200_OK)
async def remove_candidate_photo(
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.remove_photo(db=db, user=current_user)


@router.post("/cv", status_code=status.HTTP_200_OK)
async def upload_or_replace_candidate_cv(
    file: UploadFile = File(...),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.upload_or_replace_cv(
        db=db, user=current_user, file=file
    )


@router.get("/cv/view", status_code=status.HTTP_200_OK)
async def view_candidate_cv(
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.get_cv_view_url(db=db, user=current_user)


@router.delete("/cv", status_code=status.HTTP_200_OK)
async def remove_candidate_cv(
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await CandidateService.remove_cv(db=db, user=current_user)