from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.deps import CurrentUser, SessionDep, StorageDep
from app.core.auth import UserManager, get_user_manager
from app.schemas.users import UserMe, UserUpdateMe
from app.services.workspaces import delete_account, personal_workspace_id

router = APIRouter(prefix="/users", tags=["users"])


async def _me(session: SessionDep, user: CurrentUser) -> UserMe:
    return UserMe(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        personal_workspace_id=await personal_workspace_id(session, user.id),
        created_at=user.created_at,
    )


@router.get("/me", response_model=UserMe)
async def get_me(session: SessionDep, user: CurrentUser) -> UserMe:
    return await _me(session, user)


@router.patch("/me", response_model=UserMe)
async def update_me(
    body: UserUpdateMe,
    session: SessionDep,
    user: CurrentUser,
    manager: Annotated[UserManager, Depends(get_user_manager)],
) -> UserMe:
    changes = body.model_dump(exclude_unset=True)
    if "password" in changes and changes["password"] is not None:
        await manager.validate_password(changes["password"], user)
    if changes:
        user = await manager.user_db.update(
            user,
            {
                **({"display_name": changes["display_name"]} if "display_name" in changes else {}),
                **(
                    {"hashed_password": manager.password_helper.hash(changes["password"])}
                    if changes.get("password")
                    else {}
                ),
            },
        )
    return await _me(session, user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(session: SessionDep, storage: StorageDep, user: CurrentUser) -> None:
    await delete_account(session, storage, user.id)
