from fastapi import APIRouter
from app.platform.modules.auth.router import router as platform_auth_router
from app.platform.modules.candidate.router import router as platform_candidate_router
from app.platform.modules.employer.router import router as platform_employer_router
from app.platform.modules.cv_intelligence.router import router as cv_intelligence_router
from app.platform.modules.jobs.employer_router import router as employer_jobs_router
from app.platform.modules.jobs.candidate_tools_router import router as candidate_job_tools_router
from app.platform.modules.applications.candidate_router import router as candidate_applications_router
from app.platform.modules.applications.employer_ats_router import router as employer_ats_router
from app.platform.modules.support.router import router as platform_support_router
from app.platform.modules.engagement.router import router as engagement_router
from app.platform.modules.reports.router import router as platform_reports_router
from app.platform.modules.billing.router import router as platform_billing_router
from app.platform.modules.cv_builder.router import router as cv_builder_router
from app.platform.modules.coins.router import router as coins_router
from app.platform.modules.notifications.router import router as notifications_router

platform_router = APIRouter(prefix="/platform")
platform_router.include_router(platform_auth_router)
platform_router.include_router(platform_employer_router)
platform_router.include_router(platform_candidate_router)
platform_router.include_router(cv_intelligence_router)
platform_router.include_router(employer_jobs_router)
platform_router.include_router(candidate_job_tools_router)
platform_router.include_router(candidate_applications_router)
platform_router.include_router(employer_ats_router)
platform_router.include_router(platform_support_router)
platform_router.include_router(engagement_router)
platform_router.include_router(platform_reports_router)
platform_router.include_router(platform_billing_router)
platform_router.include_router(cv_builder_router)
platform_router.include_router(coins_router)
platform_router.include_router(notifications_router)