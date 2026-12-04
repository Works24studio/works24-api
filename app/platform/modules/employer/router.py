from fastapi import APIRouter, Depends, File, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.platform.modules.employer.repository import EmployerRepository
from app.platform.modules.employer.schemas import (
    AgencyClientCreateRequest,
    AgencyClientResponse,
    HiringProfileDraftRequest,
    HiringProfileResponse,
    HiringProfileSubmitRequest,
    SwitchAccountTypeRequest,
    TeamMemberInviteRequest,
    TeamMemberResponse,
)
from app.platform.modules.employer.service import EmployerService
from app.shared.guards.platform_guard import CompanyScopedPrincipal, require_company_permission
from app.shared.rbac.constants import PermissionCode

router = APIRouter(prefix="/employer", tags=["Employer & Agency Hiring Profile"])


@router.get("/form-options", status_code=status.HTTP_200_OK)
async def get_hiring_form_options():
    return EmployerService.get_form_metadata()


@router.get("/profile", response_model=HiringProfileResponse, status_code=status.HTTP_200_OK)
async def get_hiring_profile(
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_READ)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.get_profile(db=db, company_id=principal.company_id)


@router.post("/profile/switch-type", response_model=HiringProfileResponse, status_code=status.HTTP_200_OK)
async def switch_hiring_account_type(
    payload: SwitchAccountTypeRequest,
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.switch_account_type(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        new_account_type=payload.new_account_type,
    )


@router.put("/profile/draft", status_code=status.HTTP_200_OK)
async def save_hiring_profile_draft(
    payload: HiringProfileDraftRequest,
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.save_draft(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        payload=payload,
    )


@router.put("/profile", response_model=HiringProfileResponse, status_code=status.HTTP_200_OK)
async def create_or_update_hiring_profile(
    payload: HiringProfileSubmitRequest,
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.submit_profile(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        payload=payload,
    )


@router.post("/logo", status_code=status.HTTP_200_OK)
async def upload_organisation_logo(
    file: UploadFile = File(...),
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.upload_or_replace_logo(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        file=file,
    )


@router.delete("/logo", status_code=status.HTTP_200_OK)
async def delete_organisation_logo(
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_WRITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.remove_logo(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
    )


@router.get("/team", response_model=list[TeamMemberResponse], status_code=status.HTTP_200_OK)
async def list_company_team(
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_PROFILE_READ)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerRepository.list_team_members(db=db, company_id=principal.company_id)


@router.post("/team/invite", response_model=TeamMemberResponse, status_code=status.HTTP_201_CREATED)
async def invite_recruiter_to_team(
    payload: TeamMemberInviteRequest,
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_MEMBERS_INVITE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.invite_team_member(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        payload=payload,
    )


@router.get("/clients", response_model=list[AgencyClientResponse], status_code=status.HTTP_200_OK)
async def list_agency_clients(
    q: str | None = Query(default=None, description="Search client company name"),
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_CLIENTS_MANAGE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerRepository.list_agency_clients(
        db=db,
        agency_company_id=principal.company_id,
        search=q,
    )


@router.post("/clients", response_model=AgencyClientResponse, status_code=status.HTTP_201_CREATED)
async def register_agency_client(
    payload: AgencyClientCreateRequest,
    principal: CompanyScopedPrincipal = Depends(
        require_company_permission(PermissionCode.COMPANY_CLIENTS_MANAGE)
    ),
    db: AsyncSession = Depends(get_db),
):
    return await EmployerService.add_agency_client(
        db=db,
        company_id=principal.company_id,
        actor_user=principal.user,
        payload=payload,
    )