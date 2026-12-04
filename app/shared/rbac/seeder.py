from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.shared.models.rbac import Permission, Role, RolePermission, UserRoleAssignment
from app.shared.models.user import User, UserCredential
from app.shared.rbac.constants import ROLE_PERMISSION_MAP, PermissionCode, RoleName


async def seed_roles_and_permissions(db: AsyncSession) -> None:
    """Idempotently seeds all canonical roles and permissions into PostgreSQL."""
    # 1. Seed Permissions
    existing_perms = {
        p.code: p for p in (await db.execute(select(Permission))).scalars().all()
    }
    for perm_code in PermissionCode:
        if perm_code.value not in existing_perms:
            perm = Permission(code=perm_code.value, description=f"Permission: {perm_code.value}")
            db.add(perm)
            existing_perms[perm_code.value] = perm
    await db.flush()

    # 2. Seed Roles & RolePermission mappings
    existing_roles = {
        r.name: r for r in (await db.execute(select(Role))).scalars().all()
    }
    for role_name, perm_list in ROLE_PERMISSION_MAP.items():
        role = existing_roles.get(role_name.value)
        if not role:
            role = Role(name=role_name.value, description=f"System role: {role_name.value}")
            db.add(role)
            await db.flush()
            existing_roles[role_name.value] = role

        existing_links = set(
            (
                await db.execute(
                    select(RolePermission.permission_id).where(RolePermission.role_id == role.id)
                )
            )
            .scalars()
            .all()
        )
        for perm_code in perm_list:
            perm_obj = existing_perms[perm_code.value]
            if perm_obj.id not in existing_links:
                db.add(RolePermission(role_id=role.id, permission_id=perm_obj.id))

    await db.commit()


async def seed_initial_super_admin(
    db: AsyncSession,
    email: str = "admin@works24.in",
    password: str = "Admin@Works24",
) -> User:
    """Creates the initial SUPER_ADMIN user if it does not already exist."""
    await seed_roles_and_permissions(db)

    user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not user:
        user = User(email=email, account_status="ACTIVE", is_verified=True)
        db.add(user)
        await db.flush()
        db.add(UserCredential(user_id=user.id, password_hash=hash_password(password)))

    super_admin_role = (
        await db.execute(select(Role).where(Role.name == RoleName.SUPER_ADMIN.value))
    ).scalar_one()

    existing_assignment = (
        await db.execute(
            select(UserRoleAssignment).where(
                UserRoleAssignment.user_id == user.id,
                UserRoleAssignment.role_id == super_admin_role.id,
                UserRoleAssignment.company_id.is_(None),
            )
        )
    ).scalar_one_or_none()

    if not existing_assignment:
        db.add(
            UserRoleAssignment(
                user_id=user.id,
                role_id=super_admin_role.id,
                company_id=None,
            )
        )

    await db.commit()
    return user