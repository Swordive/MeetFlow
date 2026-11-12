import uuid

import pytest

from app.dependencies import ROLE_RANK, require_role
from app.models import User
from app.models.enums import Role
from app.services.errors import ServiceError
from app.services.user_service import _assert_may_manage


def make_user(role: Role) -> User:
    return User(id=uuid.uuid4(), email=f"{role.value}@x.com", hashed_password="x", role=role)


def test_role_ranking_order():
    assert ROLE_RANK[Role.EMPLOYEE] < ROLE_RANK[Role.MANAGER] < ROLE_RANK[Role.ADMIN] < ROLE_RANK[Role.SUPER_ADMIN]


@pytest.mark.parametrize(
    "role,minimum,allowed",
    [
        (Role.EMPLOYEE, Role.MANAGER, False),
        (Role.MANAGER, Role.MANAGER, True),
        (Role.MANAGER, Role.ADMIN, False),
        (Role.ADMIN, Role.ADMIN, True),
        (Role.SUPER_ADMIN, Role.ADMIN, True),
    ],
)
async def test_require_role(role, minimum, allowed):
    from fastapi import HTTPException

    checker = require_role(minimum)
    if allowed:
        assert (await checker(make_user(role))).role == role
    else:
        with pytest.raises(HTTPException) as exc:
            await checker(make_user(role))
        assert exc.value.status_code == 403


def test_admin_cannot_touch_admins_or_grant_admin():
    admin = make_user(Role.ADMIN)
    with pytest.raises(ServiceError):
        _assert_may_manage(admin, make_user(Role.ADMIN), None)
    with pytest.raises(ServiceError):
        _assert_may_manage(admin, make_user(Role.EMPLOYEE), Role.ADMIN)
    _assert_may_manage(admin, make_user(Role.EMPLOYEE), Role.MANAGER)  # allowed


def test_super_admin_can_manage_admins_but_not_self():
    sa = make_user(Role.SUPER_ADMIN)
    _assert_may_manage(sa, make_user(Role.ADMIN), Role.MANAGER)
    with pytest.raises(ServiceError):
        _assert_may_manage(sa, sa, Role.EMPLOYEE)
