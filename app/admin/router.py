from fastapi import APIRouter
from app.admin.modules.auth.router import router as admin_auth_router
from app.admin.modules.candidate_governance.router import router as candidate_governance_router
from app.admin.modules.employer_governance.router import router as employer_governance_router
from app.admin.modules.cv_intelligence_governance.router import router as cv_intelligence_governance_router
from app.admin.modules.job_moderation.router import router as admin_job_moderation_router
from app.admin.modules.application_governance.router import router as admin_application_governance_router
from app.admin.modules.support_crm.router import router as admin_support_crm_router
from app.admin.modules.crm_governance.router import router as admin_crm_governance_router
from app.admin.modules.overview.router import router as admin_overview_router
from app.admin.modules.reports.router import router as admin_reports_router
from app.admin.modules.platform_ops.router import router as admin_platform_ops_router
from app.admin.modules.billing.router import router as admin_billing_router
from app.admin.modules.coins_governance.router import router as admin_coins_router
from app.admin.modules.announcements.router import router as admin_announcements_router

admin_router = APIRouter(prefix="/admin")
admin_router.include_router(admin_auth_router)
admin_router.include_router(admin_overview_router)
admin_router.include_router(employer_governance_router)
admin_router.include_router(candidate_governance_router)
admin_router.include_router(cv_intelligence_governance_router)
admin_router.include_router(admin_job_moderation_router)
admin_router.include_router(admin_application_governance_router)
admin_router.include_router(admin_support_crm_router)
admin_router.include_router(admin_crm_governance_router)
admin_router.include_router(admin_reports_router)
admin_router.include_router(admin_platform_ops_router)
admin_router.include_router(admin_billing_router)
admin_router.include_router(admin_coins_router)
admin_router.include_router(admin_announcements_router)