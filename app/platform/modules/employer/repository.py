from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import cache_get_json, cache_set_json
from app.shared.models.company import AgencyClient, Company, CompanyMember
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.user import User


class EmployerRepository:
    @staticmethod
    async def get_company_by_id(db: AsyncSession, company_id: UUID) -> Company | None:
        return (await db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()

    @staticmethod
    async def list_team_members(db: AsyncSession, company_id: UUID) -> list[dict]:
        cache_key = f"employer:team:{company_id}"
        cached = await cache_get_json(cache_key)
        if cached is not None:
            return cached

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
                    "membership_id": str(member.id),
                    "user_id": str(user.id),
                    "email": user.email,
                    "job_title": member.job_title,
                    "membership_status": member.membership_status,
                    "roles": [],
                },
            )
            if role_name and role_name not in entry["roles"]:
                entry["roles"].append(role_name)

        result = list(members_map.values())
        await cache_set_json(cache_key, result, ttl_seconds=60)
        return result

    @staticmethod
    async def list_agency_clients(
        db: AsyncSession, agency_company_id: UUID, search: str | None = None
    ) -> list[AgencyClient]:
        stmt = select(AgencyClient).where(AgencyClient.agency_company_id == agency_company_id)
        if search:
            stmt = stmt.where(AgencyClient.client_name.ilike(f"%{search.strip()}%"))
        stmt = stmt.order_by(AgencyClient.client_name.asc())
        return list((await db.execute(stmt)).scalars().all())

    @staticmethod
    async def get_agency_client_by_name(
        db: AsyncSession, agency_company_id: UUID, client_name: str
    ) -> AgencyClient | None:
        stmt = select(AgencyClient).where(
            AgencyClient.agency_company_id == agency_company_id,
            AgencyClient.client_name.ilike(client_name.strip()),
        )
        return (await db.execute(stmt)).scalar_one_or_none()