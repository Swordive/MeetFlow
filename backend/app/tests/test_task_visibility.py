import uuid

from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from app.models import Task, User
from app.models.enums import Role
from app.services.task_service import visibility_clause


def _sql(role, eid):
    user = User(id=uuid.uuid4(), email="x@y.com", hashed_password="x", role=role, employee_id=eid)
    return str(select(Task.id).where(visibility_clause(user)).compile(dialect=postgresql.dialect()))


def test_visibility_is_role_shaped():
    admin = _sql(Role.ADMIN, None)
    manager = _sql(Role.MANAGER, uuid.uuid4())
    employee = _sql(Role.EMPLOYEE, uuid.uuid4())
    assert "assignee_id" not in admin and "created_by_user_id" not in admin  # admins: no filter
    assert "created_by_user_id" in manager and "manager_id" in manager  # managers: own and direct reports
    assert "assignee_id" in employee and "created_by_user_id" not in employee  # employees: only assigned to them


def test_user_without_employee_record_sees_nothing_as_employee():
    assert "false" in _sql(Role.EMPLOYEE, None).lower() or "0 = 1" in _sql(Role.EMPLOYEE, None)
