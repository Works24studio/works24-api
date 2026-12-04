from uuid import UUID
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.models.audit import AuditLog
from app.shared.models.company import AgencyClient, Company, CompanyMember
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.user import User


class EmployerGovernanceRepository:
    @staticmethod
    async def list_companies(
        db: AsyncSession,
        verification_status: str | None = None,
        account_type: str | None = None,
        profile_status: str | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[list[Company], int]:
        filters = []
        if verification_status:
            filters.append(Company.verification_status == verification_status)
        if account_type:
            filters.append(Company.account_type == account_type)
        if profile_status:
            filters.append(Company.profile_status == profile_status)
        if search:
            term = f"%{search.strip()}%"
            filters.append((Company.name.ilike(term)) | (Company.work_email.ilike(term)))

        total_stmt = select(func.count(Company.id)).where(*filters)
        total = (await db.execute(total_stmt)).scalar_one()

        stmt = (
            select(Company)
            .where(*filters)
            .order_by(Company.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        items = list((await db.execute(stmt)).scalars().all())
        return items, total

    @staticmethod
    async def get_company(db: AsyncSession, company_id: UUID) -> Company | None:
        return (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()

    @staticmethod
    async def get_company_members_detail(db: AsyncSession, company_id: UUID) -> list[dict]:
        stmt = (
            select(CompanyMember, User, Role.name)
            .join(User, User.id == CompanyMember.user_id)
            .outerjoin(
                UserRoleAssignment,
                (UserRoleAssignment.user_id == User.id) & (UserRoleAssignment.company_id == company_id),
            )
            .outerjoin(Role, Role.id == UserRoleAssignment.role_id)
            .where(CompanyMember.company_id == company_id)
        )
        rows = (await db.execute(stmt)).all()

        members_map: dict[UUID, dict] = {}
        for member, user, role_name in rows:
            entry = members_map.setdefault(
                member.id,
                {
                    "membership_id": member.id,
                    "user_id": user.id,
                    "email": user.email,
                    "phone": user.phone,
                    "account_status": user.account_status,
                    "job_title": member.job_title,
                    "membership_status": member.membership_status,
                    "roles": [],
                },
            )
            if role_name and role_name not in entry["roles"]:
                entry["roles"].append(role_name)
        return list(members_map.values())

    @staticmethod
    async def get_company_clients(db: AsyncSession, company_id: UUID) -> list[AgencyClient]:
        stmt = (
            select(AgencyClient)
            .where(AgencyClient.agency_company_id == company_id)
            .order_by(AgencyClient.created_at.desc())
        )
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def list_audit_logs(
        db: AsyncSession,
        resource_type: str | None = None,
        action: str | None = None,
        actor_user_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[dict], int]:
        filters = []
        if resource_type:
            filters.append(AuditLog.resource_type == resource_type.upper())
        if action:
            filters.append(AuditLog.action.ilike(f"%{action.strip()}%"))
        if actor_user_id:
            filters.append(AuditLog.actor_user_id == actor_user_id)

        total_stmt = select(func.count(AuditLog.id)).where(*filters)
        total = (await db.execute(total_stmt)).scalar_one()

        stmt = (
            select(AuditLog, User.email)
            .outerjoin(User, User.id == AuditLog.actor_user_id)
            .where(*filters)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await db.execute(stmt)).all()
        items = [
            {
                "id": log.id,
                "actor_user_id": log.actor_user_id,
                "actor_email": email,
                "action": log.action,
                "resource_type": log.resource_type,
                "resource_id": log.resource_id,
                "created_at": log.created_at,
            }
            for log, email in rows
        ]
        return items, total