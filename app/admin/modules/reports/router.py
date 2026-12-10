from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.modules.reports.schemas import (
    AdminReportPreviewResponse,
    AdminReportRequest,
)
from app.admin.modules.reports.service import ADMIN_REPORT_CATALOG, AdminReportService
from app.core.database import get_db
from app.shared.guards.admin_guard import require_admin_permission
from app.shared.models.user import User
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/reports", tags=["Super Admin Reports & Analytics"])


@router.get("/catalog", status_code=status.HTTP_200_OK)
async def get_admin_reports_catalog(
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
):
    return {
        "categories": [
            {"key": "BUSINESS_GROWTH", "label": "Business & Growth"},
            {"key": "EMPLOYER_CONSULTANCY", "label": "Employer & Consultancy"},
            {"key": "CANDIDATE", "label": "Candidate Reports"},
            {"key": "JOBS_RECRUITMENT", "label": "Jobs & Recruitment"},
            {"key": "REVENUE_SUBSCRIPTIONS", "label": "Revenue & Subscriptions"},
            {"key": "AI_RESUME_DB", "label": "AI & Resume Database"},
            {"key": "ADMIN_SECURITY", "label": "Administration & Security"},
        ],
        "reports": ADMIN_REPORT_CATALOG,
        "supported_formats": ["xlsx", "pdf", "csv"],
    }


@router.post("/preview", response_model=AdminReportPreviewResponse, status_code=status.HTTP_200_OK)
async def preview_admin_report(
    payload: AdminReportRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    data = await AdminReportService.build_dataset(db, admin_user, payload)
    return AdminReportPreviewResponse(
        report_key=data["report_key"],
        title=data["title"],
        subtitle=data["subtitle"],
        generated_at=data["generated_at"],
        pii_masked=data["pii_masked"],
        headers=data["headers"],
        rows=data["rows"][:1000],
        total_rows=data["total_rows"],
        summary_metrics=data["summary_metrics"],
    )


@router.post("/generate", status_code=status.HTTP_200_OK)
async def download_admin_report(
    payload: AdminReportRequest,
    admin_user: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    file_bytes, filename, media_type = await AdminReportService.generate_and_log_export(
        db=db,
        admin_user=admin_user,
        payload=payload,
    )
    return Response(
        content=file_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/export-history", status_code=status.HTTP_200_OK)
async def list_admin_export_history(
    limit: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_admin_permission(PermissionCode.ADMIN_AUDIT_READ)),
    db: AsyncSession = Depends(get_db),
):
    items = await AdminReportService.get_export_history(db, limit=limit)
    return {"total": len(items), "items": items}