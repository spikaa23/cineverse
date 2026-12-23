from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.infrastructure.models.user import User, UserProfile


class UserRepository:
    """Data-access repository for User and UserProfile entities"""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_id(self, user_id: UUID) -> User | None:
        """Fetch a user with their profile by primary key"""
        stmt = select(User).options(joinedload(User.profile)).where(User.id == user_id)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_email(self, email: str) -> User | None:
        """Fetch a user with their profile by email address"""
        stmt = select(User).options(joinedload(User.profile)).where(User.email == email)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none()

    async def exists_by_email(self, email: str) -> bool:
        """Check if a user exists with the given email address"""
        stmt = select(User.id).where(User.email == email).limit(1)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def exists_by_username(self, username: str) -> bool:
        """Check if a user exists with the given username"""
        stmt = select(UserProfile.user_id).where(UserProfile.username == username).limit(1)
        result = await self._session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def create(
        self,
        *,
        email: str,
        password_hash: str,
        username: str,
        display_name: str,
    ) -> User:
        """Stage a new User and linked UserProfile inside the current transaction"""
        user = User(
            email=email,
            password_hash=password_hash,
            profile=UserProfile(
                username=username,
                display_name=display_name,
            ),
        )
        self._session.add(user)
        await self._session.flush()
        return user
