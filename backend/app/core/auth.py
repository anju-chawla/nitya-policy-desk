"""fastapi-users wiring: JWT bearer auth, user manager, register/login routers."""

import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi_users import (
    BaseUserManager,
    FastAPIUsers,
    InvalidPasswordException,
    UUIDIDMixin,
    schemas,
)
from fastapi_users.authentication import AuthenticationBackend, BearerTransport, JWTStrategy
from fastapi_users_db_sqlalchemy import SQLAlchemyUserDatabase
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_session
from app.models import User
from app.services.workspaces import create_personal_workspace

MIN_PASSWORD_LENGTH = 8


class WorkspaceAwareUserDatabase(SQLAlchemyUserDatabase[User, uuid.UUID]):
    """Creates the user and their personal workspace in one transaction."""

    async def create(self, create_dict: dict[str, Any]) -> User:
        user = self.user_table(**create_dict)
        self.session.add(user)
        await self.session.flush()
        ws = await create_personal_workspace(self.session, user)
        await self.session.commit()
        await self.session.refresh(user)
        # Not a column: read by the UserRead response schema.
        user.personal_workspace_id = ws.id  # type: ignore[attr-defined]
        return user


class UserManager(UUIDIDMixin, BaseUserManager[User, uuid.UUID]):
    async def validate_password(self, password: str, user: schemas.UC | User) -> None:
        if len(password) < MIN_PASSWORD_LENGTH:
            raise InvalidPasswordException(
                reason=f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
            )
        if user.email.split("@")[0].lower() in password.lower():
            raise InvalidPasswordException(reason="Password must not contain your email name.")


async def get_user_db(
    session: Annotated[AsyncSession, Depends(get_session)],
) -> AsyncIterator[WorkspaceAwareUserDatabase]:
    yield WorkspaceAwareUserDatabase(session, User)


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


async def get_user_manager(
    request: Request,
    user_db: Annotated[WorkspaceAwareUserDatabase, Depends(get_user_db)],
) -> AsyncIterator[UserManager]:
    manager = UserManager(user_db)
    secret = _settings(request).jwt_secret
    manager.reset_password_token_secret = secret
    manager.verification_token_secret = secret
    yield manager


def get_jwt_strategy(request: Request) -> JWTStrategy[User, uuid.UUID]:
    settings = _settings(request)
    return JWTStrategy(secret=settings.jwt_secret, lifetime_seconds=settings.jwt_lifetime_seconds)


bearer_transport = BearerTransport(tokenUrl="/api/v1/auth/jwt/login")
auth_backend = AuthenticationBackend(
    name="jwt", transport=bearer_transport, get_strategy=get_jwt_strategy
)
fastapi_users = FastAPIUsers[User, uuid.UUID](get_user_manager, [auth_backend])

current_user = fastapi_users.current_user(active=True)
current_user_optional = fastapi_users.current_user(active=True, optional=True)
