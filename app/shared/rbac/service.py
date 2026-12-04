from dataclasses import dataclass
from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.models.company import Company, CompanyMember
from app.shared.models.rbac import Permission, Role, RolePermission, UserRoleAssignment


@dataclass
class CompanyScopeContext:
    company_id: UUID
    company_name: str
    account_type: str
    verification_status: str
    roles: list[str]
    permissions: list[str]


@dataclass
class UserAuthorizationContext:
    global_roles: list[str]
    global_permissions: list[str]
    companies: list[CompanyScopeContext]


class PermissionService:
    @staticmethod
    async def get_user_authorization_context(
        db: AsyncSession,
        user_id: UUID,
    ) -> UserAuthorizationContext:
        """
        Hydrates all global roles/permissions and active company-scoped roles/permissions
        for a user during login or /me hydration.
        """
        stmt = (
            select(
                UserRoleAssignment.company_id,
                Role.name.label("role_name"),
                Permission.code.label("permission_code"),
            )
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .outerjoin(RolePermission, RolePermission.role_id == Role.id)
            .outerjoin(Permission, Permission.id == RolePermission.permission_id)
            .where(UserRoleAssignment.user_id == user_id)
        )
        rows = (await db.execute(stmt)).all()

        global_roles: set[str] = set()
        global_perms: set[str] = set()
        company_roles_map: dict[UUID, set[str]] = {}
        company_perms_map: dict[UUID, set[str]] = {}

        for row in rows:
            if row.company_id is None:
                global_roles.add(row.role_name)
                if row.permission_code:
                    global_perms.add(row.permission_code)
            else:
                company_roles_map.setdefault(row.company_id, set()).add(row.role_name)
                if row.permission_code:
                    company_perms_map.setdefault(row.company_id, set()).add(row.permission_code)

        companies: list[CompanyScopeContext] = []
        if company_roles_map:
            comp_stmt = (
                select(Company, CompanyMember.membership_status)
                .join(CompanyMember, CompanyMember.company_id == Company.id)
                .where(
                    CompanyMember.user_id == user_id,
                    CompanyMember.membership_status == "ACTIVE",
                    Company.id.in_(list(company_roles_map.keys())),
                )
            )
            comp_rows = (await db.execute(comp_stmt)).all()
            for company, _ in comp_rows:
                companies.append(
                    CompanyScopeContext(
                        company_id=company.id,
                        company_name=company.name,
                        account_type=company.account_type,
                        verification_status=company.verification_status,
                        roles=sorted(company_roles_map.get(company.id, set())),
                        permissions=sorted(company_perms_map.get(company.id, set())),
                    )
                )

        return UserAuthorizationContext(
            global_roles=sorted(global_roles),
            global_permissions=sorted(global_perms),
            companies=companies,
        )

    @staticmethod
    async def has_permission(
        db: AsyncSession,
        user_id: UUID,
        permission_code: str,
        company_id: UUID | None = None,
    ) -> bool:
        query = (
            select(Permission.id)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(Role, Role.id == RolePermission.role_id)
            .join(UserRoleAssignment, UserRoleAssignment.role_id == Role.id)
            .where(
                UserRoleAssignment.user_id == user_id,
                Permission.code == permission_code,
            )
        )

        if company_id is not None:
            query = query.join(
                CompanyMember,
                (CompanyMember.company_id == UserRoleAssignment.company_id)
                & (CompanyMember.user_id == user_id)
                & (CompanyMember.membership_status == "ACTIVE"),
            ).where(UserRoleAssignment.company_id == company_id)
        else:
            query = query.where(UserRoleAssignment.company_id.is_(None))

        result = await db.execute(query.limit(1))
        return result.scalar_one_or_none() is not None