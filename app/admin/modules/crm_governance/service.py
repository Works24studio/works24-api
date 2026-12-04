from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import log_audit_event
from app.core.exceptions import ResourceNotFoundError, Works24Exception
from app.core.security import hash_password
from app.shared.models.application import JobApplication
from app.shared.models.audit import AuditLog
from app.shared.models.candidate import CandidateProfile
from app.shared.models.company import Company, CompanyMember
from app.shared.models.rbac import Role, UserRoleAssignment
from app.shared.models.support import SupportTicket
from app.shared.models.user import RefreshToken, User, UserCredential

INTERNAL_STAFF_ROLES = ["SUPER_ADMIN", "SUPPORT_LEAD", "SUPPORT_AGENT"]


class AdminCrmGovernanceService:
    @staticmethod
    async def list_internal_staff(db: AsyncSession) -> list[dict]:
        stmt = (
            select(User, Role.name)
            .join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
            .join(Role, Role.id == UserRoleAssignment.role_id)
            .where(
                UserRoleAssignment.company_id.is_(None),
                Role.name.in_(INTERNAL_STAFF_ROLES),
            )
            .order_by(User.created_at.desc())
        )
        rows = (await db.execute(stmt)).all()
        staff_map: dict[UUID, dict] = {}
        for u, role_name in rows:
            if u.id not in staff_map:
                staff_map[u.id] = {
                    "user_id": u.id,
                    "email": u.email,
                    "account_status": u.account_status,
                    "is_verified": u.is_verified,
                    "roles": [],
                    "created_at": u.created_at,
                }
            if role_name not in staff_map[u.id]["roles"]:
                staff_map[u.id]["roles"].append(role_name)
        return list(staff_map.values())

    @staticmethod
    async def provision_staff_member(
        db: AsyncSession,
        email: str,
        password: str,
        role_name: str,
        actor_admin: User,
    ) -> dict:
        norm_email = email.strip().lower()
        existing = (await db.execute(select(User).where(User.email == norm_email))).scalar_one_or_none()
        if existing:
            raise Works24Exception(
                message="A user with this email already exists.",
                status_code=409,
                code="EMAIL_ALREADY_EXISTS",
            )

        role = (await db.execute(select(Role).where(Role.name == role_name))).scalar_one_or_none()
        if not role:
            raise ResourceNotFoundError(f"Role {role_name} not seeded in database.")

        staff_user = User(email=norm_email, account_status="ACTIVE", is_verified=True)
        db.add(staff_user)
        await db.flush()

        db.add(UserCredential(user_id=staff_user.id, password_hash=hash_password(password)))
        db.add(UserRoleAssignment(user_id=staff_user.id, role_id=role.id, company_id=None))

        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action=f"ADMIN_STAFF_PROVISIONED_{role_name}",
            resource_type="USER",
            resource_id=staff_user.id,
        )
        await db.commit()
        return {
            "user_id": staff_user.id,
            "email": staff_user.email,
            "account_status": staff_user.account_status,
            "roles": [role_name],
        }

    @staticmethod
    async def update_staff_role(
        db: AsyncSession,
        staff_user_id: UUID,
        new_role_name: str,
        actor_admin: User,
    ) -> dict:
        if staff_user_id == actor_admin.id and new_role_name != "SUPER_ADMIN":
            raise Works24Exception(
                message="You cannot demote your own Super Admin role.",
                status_code=400,
                code="SELF_DEMOTION_FORBIDDEN",
            )

        target_user = (await db.execute(select(User).where(User.id == staff_user_id))).scalar_one_or_none()
        if not target_user:
            raise ResourceNotFoundError("Staff user not found.")

        new_role = (await db.execute(select(Role).where(Role.name == new_role_name))).scalar_one_or_none()
        if not new_role:
            raise ResourceNotFoundError(f"Role {new_role_name} not found.")

        # Remove existing global internal staff roles and assign the new role
        existing_assignments = (
            await db.execute(
                select(UserRoleAssignment)
                .join(Role, Role.id == UserRoleAssignment.role_id)
                .where(
                    UserRoleAssignment.user_id == target_user.id,
                    UserRoleAssignment.company_id.is_(None),
                    Role.name.in_(INTERNAL_STAFF_ROLES),
                )
            )
        ).scalars().all()
        for a in existing_assignments:
            await db.delete(a)
        await db.flush()

        db.add(UserRoleAssignment(user_id=target_user.id, role_id=new_role.id, company_id=None))
        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action=f"ADMIN_STAFF_ROLE_SET_{new_role_name}",
            resource_type="USER",
            resource_id=target_user.id,
        )
        await db.commit()
        return {
            "user_id": target_user.id,
            "email": target_user.email,
            "roles": [new_role_name],
        }

    @staticmethod
    async def list_platform_users(
        db: AsyncSession,
        account_status: str | None = None,
        role_filter: str | None = None,
        search: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        filters = []
        if account_status:
            filters.append(User.account_status == account_status)
        if search:
            term = f"%{search.strip()}%"
            filters.append(or_(User.email.ilike(term), User.phone.ilike(term)))

        stmt = select(User).where(*filters).order_by(User.created_at.desc())
        if role_filter:
            stmt = (
                stmt.join(UserRoleAssignment, UserRoleAssignment.user_id == User.id)
                .join(Role, Role.id == UserRoleAssignment.role_id)
                .where(Role.name == role_filter)
                .distinct()
            )

        all_users = list((await db.execute(stmt)).scalars().all())
        total = len(all_users)
        page_users = all_users[offset : offset + limit]

        user_ids = [u.id for u in page_users]
        roles_by_user: dict[UUID, list[str]] = {uid: [] for uid in user_ids}
        if user_ids:
            r_rows = (
                await db.execute(
                    select(UserRoleAssignment.user_id, Role.name)
                    .join(Role, Role.id == UserRoleAssignment.role_id)
                    .where(UserRoleAssignment.user_id.in_(user_ids))
                )
            ).all()
            for uid, rname in r_rows:
                if rname not in roles_by_user[uid]:
                    roles_by_user[uid].append(rname)

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [
                {
                    "user_id": u.id,
                    "email": u.email,
                    "phone": u.phone,
                    "account_status": u.account_status,
                    "is_verified": u.is_verified,
                    "roles": roles_by_user.get(u.id, []),
                    "created_at": u.created_at,
                }
                for u in page_users
            ],
        }

    @staticmethod
    async def get_user_360_crm_dossier(db: AsyncSession, user_id: UUID) -> dict:
        user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
        if not user:
            raise ResourceNotFoundError("User not found.")

        r_rows = (
            await db.execute(
                select(Role.name, UserRoleAssignment.company_id)
                .join(Role, Role.id == UserRoleAssignment.role_id)
                .where(UserRoleAssignment.user_id == user.id)
            )
        ).all()

        # Candidate Context
        cand_prof = (
            await db.execute(select(CandidateProfile).where(CandidateProfile.user_id == user.id))
        ).scalar_one_or_none()
        cand_summary = None
        if cand_prof:
            app_count = (
                await db.execute(
                    select(func.count(JobApplication.id)).where(
                        JobApplication.candidate_profile_id == cand_prof.id
                    )
                )
            ).scalar_one()
            cand_summary = {
                "profile_id": cand_prof.id,
                "full_name": cand_prof.full_name,
                "experience_mode": cand_prof.experience_mode,
                "current_city": cand_prof.current_city,
                "completeness_score": cand_prof.completeness_score,
                "cv_quality_score": float(cand_prof.cv_quality_score) if cand_prof.cv_quality_score is not None else None,
                "cv_match_score": cand_prof.cv_match_score,
                "total_applications": app_count,
            }

        # Company / Employer / Agency Memberships
        comp_rows = (
            await db.execute(
                select(Company, CompanyMember.membership_status)
                .join(CompanyMember, CompanyMember.company_id == Company.id)
                .where(CompanyMember.user_id == user.id)
            )
        ).all()
        companies_summary = [
            {
                "company_id": c.id,
                "company_name": c.name,
                "account_type": c.account_type,
                "verification_status": c.verification_status,
                "membership_status": m_status,
            }
            for c, m_status in comp_rows
        ]

        # Support Ticket History
        tickets = (
            await db.execute(
                select(SupportTicket)
                .where(SupportTicket.requester_user_id == user.id)
                .order_by(SupportTicket.created_at.desc())
                .limit(20)
            )
        ).scalars().all()

        return {
            "user": {
                "user_id": user.id,
                "email": user.email,
                "phone": user.phone,
                "account_status": user.account_status,
                "is_verified": user.is_verified,
                "created_at": user.created_at,
                "role_assignments": [
                    {"role": rname, "company_id": str(cid) if cid else None} for rname, cid in r_rows
                ],
            },
            "candidate_context": cand_summary,
            "company_workspaces": companies_summary,
            "support_tickets": [
                {
                    "ticket_id": t.id,
                    "ticket_code": t.ticket_code,
                    "category": t.category,
                    "priority": t.priority,
                    "status": t.status,
                    "subject": t.subject,
                    "created_at": t.created_at,
                }
                for t in tickets
            ],
        }

    @staticmethod
    async def update_user_account_status(
        db: AsyncSession,
        target_user_id: UUID,
        new_status: str,
        reason: str,
        actor_admin: User,
    ) -> dict:
        if target_user_id == actor_admin.id and new_status == "SUSPENDED":
            raise Works24Exception(
                message="You cannot suspend your own Super Admin account.",
                status_code=400,
                code="SELF_SUSPEND_FORBIDDEN",
            )

        user = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
        if not user:
            raise ResourceNotFoundError("User not found.")

        user.account_status = new_status
        if new_status == "SUSPENDED":
            await db.execute(
                update(RefreshToken)
                .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
                .values(revoked_at=datetime.now(timezone.utc))
            )

        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action=f"ADMIN_USER_STATUS_{new_status}",
            resource_type="USER",
            resource_id=user.id,
        )
        await db.commit()
        return {
            "user_id": user.id,
            "email": user.email,
            "account_status": user.account_status,
            "reason_logged": reason,
        }

    @staticmethod
    async def revoke_all_user_sessions(
        db: AsyncSession, target_user_id: UUID, actor_admin: User
    ) -> dict:
        user = (await db.execute(select(User).where(User.id == target_user_id))).scalar_one_or_none()
        if not user:
            raise ResourceNotFoundError("User not found.")

        await db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(timezone.utc))
        )
        await log_audit_event(
            db=db,
            actor_user_id=actor_admin.id,
            action="ADMIN_FORCE_REVOKED_USER_SESSIONS",
            resource_type="USER",
            resource_id=user.id,
        )
        await db.commit()
        return {"message": f"All active sessions revoked for {user.email}."}