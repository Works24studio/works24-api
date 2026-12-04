from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.shared.models.candidate import CandidateProfile
from app.shared.models.rbac import Role
from app.shared.models.user import RefreshToken, User, UserCredential


class PlatformAuthRepository:
    @staticmethod
    async def get_user_by_email(db: AsyncSession, email: str) -> User | None:
        stmt = select(User).where(User.email == email)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_user_with_credential(db: AsyncSession, email: str) -> tuple[User, UserCredential] | None:
        stmt = (
            select(User, UserCredential)
            .join(UserCredential, UserCredential.user_id == User.id)
            .where(User.email == email)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1]) if row else None

    @staticmethod
    async def get_role_by_name(db: AsyncSession, role_name: str) -> Role:
        stmt = select(Role).where(Role.name == role_name)
        return (await db.execute(stmt)).scalar_one()

    @staticmethod
    async def get_candidate_profile(db: AsyncSession, user_id: UUID) -> CandidateProfile | None:
        stmt = select(CandidateProfile).where(CandidateProfile.user_id == user_id)
        return (await db.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_refresh_token_with_user(
        db: AsyncSession, token_hash: str
    ) -> tuple[RefreshToken, User] | None:
        stmt = (
            select(RefreshToken, User)
            .join(User, User.id == RefreshToken.user_id)
            .where(RefreshToken.token_hash == token_hash)
        )
        row = (await db.execute(stmt)).first()
        return (row[0], row[1]) if row else None