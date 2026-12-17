from uuid import UUID
from fastapi import APIRouter, Depends, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.cv_builder.schemas import CvBuilderDocumentSchema
from app.platform.modules.cv_builder.service import CvBuilderService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/cv-builder", tags=["Design Your CV"])


class CreateOtherPersonProfileRequest(BaseModel):
    display_name: str
    permission_confirmed: bool


class CreateDocumentRequest(BaseModel):
    person_profile_id: UUID
    title: str = "Untitled CV"
    template_key: str = "ats_classic"
    source_document_id: UUID | None = None


@router.get("/workspace", status_code=status.HTTP_200_OK)
async def get_workspace(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.get_workspace(db, current_user)


@router.post("/profiles", status_code=status.HTTP_201_CREATED)
async def create_other_person_profile(
    payload: CreateOtherPersonProfileRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.create_other_person_profile(
        db=db,
        user=current_user,
        display_name=payload.display_name,
        permission_confirmed=payload.permission_confirmed,
    )


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def create_or_duplicate_document(
    payload: CreateDocumentRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.create_or_duplicate_document(
        db=db,
        user=current_user,
        person_profile_id=payload.person_profile_id,
        title=payload.title,
        template_key=payload.template_key,
        source_document_id=payload.source_document_id,
    )


@router.delete("/documents/{doc_id}", status_code=status.HTTP_200_OK)
async def delete_document(
    doc_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.delete_document(db, current_user, doc_id)


@router.get("/prefill-from-profile", response_model=CvBuilderDocumentSchema)
async def prefill_from_profile(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.prefill_from_profile(db, current_user)


@router.post("/documents/{doc_id}/quality-check", status_code=status.HTTP_200_OK)
async def check_draft_quality(
    doc_id: UUID,
    payload: CvBuilderDocumentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.check_draft_quality(db, current_user, doc_id, payload)


@router.get("/documents/{doc_id}/compare", status_code=status.HTTP_200_OK)
async def compare_with_existing_cv(
    doc_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    return await CvBuilderService.compare_with_existing_cv(db, current_user, doc_id)


@router.post("/documents/{doc_id}/export-pdf")
async def export_pdf(
    doc_id: UUID,
    payload: CvBuilderDocumentSchema,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)
    ),
):
    pdf_bytes, filename, balance_after, charged = (
        await CvBuilderService.export_pdf_with_coin_gate(
            db, current_user, doc_id, payload
        )
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Coin-Balance": str(balance_after),
            "X-Coin-Charged": "1" if charged else "0",
            "Cache-Control": "no-store",
        },
    )