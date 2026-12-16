from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.cv_builder.schemas import (
    CvBuilderDocumentSchema,
    CvBuilderDraftSaveResponse,
    CvBuilderStateResponse,
)
from app.platform.modules.cv_builder.service import CvBuilderService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/cv-builder", tags=["Candidate ATS CV Builder (Beta)"])


@router.get("/state", response_model=CvBuilderStateResponse)
async def get_cv_builder_state(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.get_state(db, current_user)


@router.get("/prefill-from-profile", response_model=CvBuilderDocumentSchema)
async def prefill_cv_from_profile(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.prefill_from_profile(db, current_user)


@router.put("/draft", response_model=CvBuilderDraftSaveResponse)
async def save_cv_builder_draft(
    payload: CvBuilderDocumentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.save_draft(db, current_user, payload)


@router.post("/generate-pdf")
async def generate_ats_cv_pdf(
    payload: CvBuilderDocumentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    pdf_bytes, filename, used, limit, remaining = (
        await CvBuilderService.generate_ats_pdf(db, current_user, payload)
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-CV-Generations-Used": str(used),
            "X-CV-Generations-Limit": str(limit),
            "X-CV-Generations-Remaining": str(remaining),
            "Cache-Control": "no-store",
        },
    )