from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.cv_intelligence.schemas import CvQualityScoreResponse
from app.platform.modules.cv_intelligence.service import CvQualityService
from app.shared.guards.platform_guard import require_candidate_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode
from app.platform.modules.cv_intelligence.schemas import CvSyncApplyRequest
from app.platform.modules.cv_intelligence.service import CvSyncService

router = APIRouter(prefix="/cv-tools", tags=["Candidate CV Intelligence Tools"])


@router.get("/quality", response_model=CvQualityScoreResponse, status_code=status.HTTP_200_OK)
async def get_cv_quality_score(
    force_reparse: bool = Query(default=False, description="Force re-download and re-parse CV"),
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """
    Requires authenticated Candidate session (guests receive 401).
    Scores uploaded CV out of 10 (Completeness 3, Clarity 3, Achievements 2, Dates 2).
    """
    return await CvQualityService.evaluate_cv_quality(
        db=db,
        user=current_user,
        force_reparse=force_reparse,
    )

@router.get("/sync", status_code=status.HTTP_200_OK)
async def get_cv_profile_sync_diff(
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """
    Runs the 100-point CV & Profile Match engine and returns side-by-side comparison cards
    (MATCHED, CONFLICT, NEW_IN_CV, MISSING_IN_CV, NEEDS_REVIEW) plus the CV Review Pop-Up summary.
    """
    return await CvSyncService.get_sync_comparison(db=db, user=current_user)


@router.post("/sync/apply", status_code=status.HTTP_200_OK)
async def apply_cv_profile_sync_updates(
    payload: CvSyncApplyRequest,
    current_user: User = Depends(require_candidate_permission(PermissionCode.CANDIDATE_CV_MANAGE)),
    db: AsyncSession = Depends(get_db),
):
    """
    Commits candidate-approved CV updates (or Accept All CV Updates while preserving MISSING_IN_CV),
    recalculates Profile Completeness & Total Tenure, and logs CANDIDATE_CV_SYNC_APPLIED.
    """
    return await CvSyncService.apply_sync_changes(db=db, user=current_user, payload=payload)