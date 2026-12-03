import datetime as dt
import uuid

from sqlalchemy import delete, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.dependencies import ROLE_RANK
from app.models import Employee, Meeting, Project, ReminderLog, Task, TaskAssignment, TaskEscalationLog, TaskUpdate, User
from app.models.enums import ConfidenceBand, EmployeeStatus, NotificationType, Role, TaskPriority, TaskStatus, TaskUpdateType
from app.schemas.outputs import TaskRead
from app.schemas.task import (
    AssignmentHistoryRead, ProgressNote, Reassign, Resolve, StatusChange, TaskCreate, TaskEdit, TaskEscalationRead, TaskHistory, TaskUpdateRead,
)
from app.services import meeting_service
from app.services.assignment_service import user_id_for_employee
from app.services.audit_service import audit
from app.services.errors import ServiceError
from app.services.notification_service import notify
from app.services.queueing import enqueue
from app.services.verification_review_logic import build_manager_approval_details
from app.services.task_state_logic import ACTIVE_STATES, TransitionError, check_transition, is_overdue, timestamp_changes


def _now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def _is_admin(user: User) -> bool:
    return ROLE_RANK[user.role] >= ROLE_RANK[Role.ADMIN]


def _apply_manager_approval(task: Task, user: User, note: str | None, fields: set[str] | list[str] | tuple[str, ...]) -> None:
    """Persist an explicit human override without rewriting the original AI field verdicts."""
    task.ai_verification_details = build_manager_approval_details(
        task.ai_verification_details,
        manager_id=str(user.id),
        note=note,
        fields=fields,
        approved_at=_now().isoformat(),
    )


# ---------- visibility and permissions ----------
def visibility_clause(user: User):
    """Admins see all tasks. Managers see tasks they created or assigned, their own, and their direct reports'.
    Employees see only tasks assigned to them."""
    if _is_admin(user):
        return true()
    eid = user.employee_id
    if user.role == Role.MANAGER:
        clauses = [Task.created_by_user_id == user.id]
        if eid:
            clauses += [Task.assignee_id == eid, Task.assigned_by_id == eid,
                        Task.assignee_id.in_(select(Employee.id).where(Employee.manager_id == eid))]
        return or_(*clauses)
    return Task.assignee_id == eid if eid else false()


async def _can_manage(db: AsyncSession, user: User, task: Task) -> bool:
    if _is_admin(user):
        return True
    if user.role != Role.MANAGER:
        return False
    eid = user.employee_id
    if task.created_by_user_id == user.id or (eid and task.assigned_by_id == eid):
        return True
    if eid and task.assignee_id:
        boss = (await db.execute(select(Employee.manager_id).where(Employee.id == task.assignee_id))).scalar_one_or_none()
        return boss == eid
    return False


async def _load(db: AsyncSession, user: User, task_id: uuid.UUID) -> Task:
    stmt = select(Task).where(Task.id == task_id, Task.deleted_at.is_(None), visibility_clause(user)).with_for_update()
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise ServiceError(404, "Task not found.")  # same answer for missing and not-yours
    return task


async def _require_manage(db: AsyncSession, user: User, task: Task) -> None:
    if not await _can_manage(db, user, task):
        raise ServiceError(403, "You do not have permission to manage this task.")


async def _active_employee(db: AsyncSession, employee_id: uuid.UUID) -> Employee:
    emp = await db.get(Employee, employee_id)
    if emp is None or emp.deleted_at is not None or emp.status != EmployeeStatus.ACTIVE:
        raise ServiceError(422, "Employee does not exist or is inactive.")
    if not (emp.email or "").strip():
        raise ServiceError(422, f"{emp.full_name} has no e-mail address in the directory, so cannot receive assignments.")
    return emp


# ---------- reading ----------
async def to_reads(db: AsyncSession, tasks: list[Task]) -> list[TaskRead]:
    ids = {t.assignee_id for t in tasks if t.assignee_id}
    names = dict((await db.execute(select(Employee.id, Employee.full_name).where(Employee.id.in_(ids)))).all()) if ids else {}
    out = []
    for t in tasks:
        read = TaskRead.model_validate(t)
        read.assignee_name = names.get(t.assignee_id)
        out.append(read)
    return out


async def list_tasks(
    db: AsyncSession, user: User, offset: int, limit: int, *, status: TaskStatus | None, assignee_id: uuid.UUID | None,
    meeting_id: uuid.UUID | None, project_id: uuid.UUID | None, overdue: bool | None, due_from: dt.date | None,
    due_to: dt.date | None, q: str | None, mine: bool,
) -> tuple[list[TaskRead], int]:
    stmt = select(Task).options(selectinload(Task.evidence)).where(Task.deleted_at.is_(None), visibility_clause(user))
    if status:
        stmt = stmt.where(Task.status == status)
    if mine:
        stmt = stmt.where(Task.assignee_id == user.employee_id) if user.employee_id else stmt.where(false())
    if assignee_id:
        stmt = stmt.where(Task.assignee_id == assignee_id)
    if meeting_id:
        stmt = stmt.where(Task.meeting_id == meeting_id)
    if project_id:
        stmt = stmt.where(Task.project_id == project_id)
    if due_from:
        stmt = stmt.where(Task.deadline_date >= due_from)
    if due_to:
        stmt = stmt.where(Task.deadline_date <= due_to)
    if q:
        stmt = stmt.where(Task.title.icontains(q, autoescape=True))
    if overdue is not None:
        today = _now().date()
        condition = (Task.deadline_date < today) & Task.status.not_in([TaskStatus.COMPLETED, TaskStatus.CANCELLED])
        stmt = stmt.where(condition if overdue else ~condition | Task.deadline_date.is_(None))
    total = (await db.execute(select(func.count()).select_from(stmt.with_only_columns(Task.id).order_by(None).subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Task.deadline_date.asc().nulls_last(), Task.created_at.desc()).offset(offset).limit(limit))).scalars().all()
    return await to_reads(db, list(rows)), total


async def get_task(db: AsyncSession, user: User, task_id: uuid.UUID, refresh: bool = False) -> TaskRead:
    stmt = select(Task).options(selectinload(Task.evidence)).where(Task.id == task_id, Task.deleted_at.is_(None), visibility_clause(user))
    if refresh:  # re-read the row's current values without marking other objects (like the user) as stale
        stmt = stmt.execution_options(populate_existing=True)
    task = (await db.execute(stmt)).scalar_one_or_none()
    if task is None:
        raise ServiceError(404, "Task not found.")
    return (await to_reads(db, [task]))[0]


async def history(db: AsyncSession, user: User, task_id: uuid.UUID) -> TaskHistory:
    await get_task(db, user, task_id)
    updates = (await db.execute(select(TaskUpdate).where(TaskUpdate.task_id == task_id).order_by(TaskUpdate.created_at))).scalars().all()
    rows = (await db.execute(
        select(TaskAssignment, Employee.full_name).outerjoin(Employee, Employee.id == TaskAssignment.employee_id)
        .where(TaskAssignment.task_id == task_id).order_by(TaskAssignment.assigned_at))).all()
    escalations = (await db.execute(
        select(TaskEscalationLog).where(TaskEscalationLog.task_id == task_id).order_by(TaskEscalationLog.created_at)
    )).scalars().all()
    return TaskHistory(
        updates=[TaskUpdateRead.model_validate(u) for u in updates],
        assignments=[AssignmentHistoryRead(employee_id=a.employee_id, employee_name=n, is_current=a.is_current,
                                           assigned_at=a.assigned_at, unassigned_at=a.unassigned_at, reason=a.reason) for a, n in rows],
        escalations=[TaskEscalationRead.model_validate(item) for item in escalations],
    )


async def _reload(db: AsyncSession, user: User, task_id: uuid.UUID) -> TaskRead:
    return await get_task(db, user, task_id, refresh=True)


def _record(db: AsyncSession, task: Task, kind: TaskUpdateType, user: User, note: str | None,
            from_status: TaskStatus | None = None, to_status: TaskStatus | None = None) -> None:
    db.add(TaskUpdate(task_id=task.id, author_user_id=user.id, update_type=kind, from_status=from_status, to_status=to_status, note=note))


# ---------- creating and editing ----------
async def create_task(db: AsyncSession, user: User, data: TaskCreate, ip: str | None) -> tuple[TaskRead, bool]:
    if data.project_id:
        project = await db.get(Project, data.project_id)
        if project is None or project.deleted_at is not None:
            raise ServiceError(422, "Project does not exist.")
    if data.meeting_id:
        await meeting_service.get_visible_meeting(db, user, data.meeting_id)
    assignee = await _active_employee(db, data.assignee_id) if data.assignee_id else None
    task = Task(
        title=data.title.strip(), description=data.description, priority=data.priority, category=data.category,
        project_id=data.project_id, meeting_id=data.meeting_id, assignee_id=assignee.id if assignee else None,
        assigned_by_id=user.employee_id, created_by_user_id=user.id, deadline_date=data.deadline_date,
        status=TaskStatus.PENDING_VERIFICATION if assignee else TaskStatus.NEEDS_CLARIFICATION,
        confidence_band=ConfidenceBand.HIGH if assignee else None,  # a manager chose the assignee: verified
        clarification_reason=None if assignee else "No assignee yet.",
    )
    db.add(task)
    await db.flush()
    _record(db, task, TaskUpdateType.STATUS_CHANGE, user, "Created manually.", None, task.status)
    await audit(db, "task.created", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip)
    await db.commit()
    queued = await enqueue("email.dispatch_task", str(task.id), False, True, queue="email") if assignee else True
    return await _reload(db, user, task.id), queued


async def update_task(db: AsyncSession, user: User, task_id: uuid.UUID, data: TaskEdit, ip: str | None) -> TaskRead:
    task = await _load(db, user, task_id)
    await _require_manage(db, user, task)
    if task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
        raise ServiceError(409, f"A {task.status.value.lower()} task cannot be edited. Reopen it first if needed.")
    changes = data.model_dump(exclude_unset=True, exclude={"reason", "clear_deadline"})
    notes: list[str] = []
    if "project_id" in changes and changes["project_id"] is not None:
        project = await db.get(Project, changes["project_id"])
        if project is None or project.deleted_at is not None:
            raise ServiceError(422, "Project does not exist.")
    for field in ("title", "priority"):
        if field in changes and changes[field] is None:
            raise ServiceError(422, f"{field} cannot be null.")
    deadline_changed = False
    if data.clear_deadline and data.deadline_date is not None:
        raise ServiceError(422, "Give either deadline_date or clear_deadline, not both.")
    if data.clear_deadline:
        new_deadline: dt.date | None = None
        deadline_changed = task.deadline_date is not None or task.deadline_needs_clarification
    elif "deadline_date" in changes and changes["deadline_date"] is not None:
        new_deadline, deadline_changed = changes["deadline_date"], changes["deadline_date"] != task.deadline_date
    else:
        new_deadline = task.deadline_date
    for field in ("title", "description", "priority", "category", "project_id"):
        if field in changes and getattr(task, field) != changes[field]:
            notes.append(f"{field} changed")
            setattr(task, field, changes[field].strip() if field == "title" else changes[field])
    if deadline_changed:
        notes.append(f"deadline changed from {task.deadline_date or task.deadline_raw or 'none'} to {new_deadline or 'none'}")
        task.deadline_date, task.deadline_needs_clarification = new_deadline, False
        # Reminder history belongs to the old deadline; clear it so reminders follow the new date.
        await db.execute(delete(ReminderLog).where(ReminderLog.task_id == task.id))
        if task.status in ACTIVE_STATES:
            await notify(db, await user_id_for_employee(db, task.assignee_id), NotificationType.SYSTEM,
                         f"Deadline changed: {task.title}", f"New deadline: {new_deadline or 'none'}", task.meeting_id, task.id)
    if notes:
        _record(db, task, TaskUpdateType.DEADLINE_CHANGE if deadline_changed else TaskUpdateType.COMMENT, user,
                "; ".join(notes) + (f". Reason: {data.reason}" if data.reason else ""))
        if task.meeting_id is not None:
            verification_details = dict(task.ai_verification_details or {})
            edits = list(verification_details.get("manager_edits", []))
            edits.append({
                "fields": [field for field in ("title", "description", "priority", "category", "project_id", "deadline_date")
                           if field in changes or (field == "deadline_date" and deadline_changed)],
                "edited_at": _now().isoformat(),
                "edited_by_user_id": str(user.id),
                "reason": data.reason,
            })
            verification_details["manager_edits"] = edits
            task.ai_verification_details = verification_details
        await audit(db, "task.edited", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip, details={"changes": notes})
    await db.commit()
    return await _reload(db, user, task_id)


# ---------- status ----------
async def change_status(db: AsyncSession, user: User, task_id: uuid.UUID, data: StatusChange, ip: str | None) -> TaskRead:
    task = await _load(db, user, task_id)
    is_assignee = user.employee_id is not None and task.assignee_id == user.employee_id
    is_manager = await _can_manage(db, user, task)
    if data.status == TaskStatus.PENDING_VERIFICATION:
        raise ServiceError(422, "Use POST /tasks/{id}/resolve to clear a flagged task: it checks the assignee and deadline.")
    try:
        check_transition(task.status.value, data.status.value, is_assignee=is_assignee, is_manager=is_manager)
    except TransitionError as exc:
        raise ServiceError(409, str(exc)) from None
    if data.status == TaskStatus.NEEDS_CLARIFICATION and not (data.note or "").strip():
        raise ServiceError(422, "Please say what is unclear (note is required).")

    previous = task.status
    for column, value in timestamp_changes(data.status.value, _now(), task.acknowledged_at, task.started_at).items():
        setattr(task, column, value)
    if previous == TaskStatus.COMPLETED:  # reopened
        task.completed_at = None
    task.status = data.status
    if data.status == TaskStatus.NEEDS_CLARIFICATION:
        task.clarification_reason = data.note.strip()
    _record(db, task, TaskUpdateType.STATUS_CHANGE, user, data.note, previous, data.status)
    await audit(db, "task.status_changed", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip,
                details={"from": previous.value, "to": data.status.value})

    if is_assignee and data.status in (TaskStatus.COMPLETED, TaskStatus.NEEDS_CLARIFICATION):
        who = await user_id_for_employee(db, task.assigned_by_id) or task.created_by_user_id
        label = "completed" if data.status == TaskStatus.COMPLETED else "needs clarification"
        await notify(db, who, NotificationType.NEEDS_CLARIFICATION if data.status == TaskStatus.NEEDS_CLARIFICATION else NotificationType.SYSTEM,
                     f"Task {label}: {task.title}", data.note, task.meeting_id, task.id)
    elif data.status == TaskStatus.CANCELLED and task.assignee_id and not is_assignee:
        await notify(db, await user_id_for_employee(db, task.assignee_id), NotificationType.SYSTEM,
                     f"Task cancelled: {task.title}", data.note, task.meeting_id, task.id)
    await db.commit()
    return await _reload(db, user, task_id)


async def acknowledge(db: AsyncSession, user: User, task_id: uuid.UUID, ip: str | None) -> TaskRead:
    row = (await db.execute(select(Task.assignee_id).where(Task.id == task_id, Task.deleted_at.is_(None), visibility_clause(user)))).first()
    if row is None:
        raise ServiceError(404, "Task not found.")
    if not (user.employee_id and row[0] == user.employee_id):
        raise ServiceError(403, "Only the person the task is assigned to can acknowledge it.")
    return await change_status(db, user, task_id, StatusChange(status=TaskStatus.ACKNOWLEDGED), ip)


async def add_progress(db: AsyncSession, user: User, task_id: uuid.UUID, data: ProgressNote, ip: str | None) -> TaskRead:
    task = await _load(db, user, task_id)
    is_assignee = user.employee_id is not None and task.assignee_id == user.employee_id
    if not (is_assignee or await _can_manage(db, user, task)):
        raise ServiceError(403, "Only the assignee or a manager can add progress updates.")
    if task.status not in ACTIVE_STATES:
        raise ServiceError(409, f"Progress cannot be added to a task that is {task.status.value}.")
    _record(db, task, TaskUpdateType.PROGRESS, user, data.note.strip())
    await db.commit()
    return await _reload(db, user, task_id)


# ---------- manager actions ----------
async def reassign(db: AsyncSession, user: User, task_id: uuid.UUID, data: Reassign, ip: str | None) -> tuple[TaskRead, bool]:
    task = await _load(db, user, task_id)
    await _require_manage(db, user, task)
    if task.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED):
        raise ServiceError(409, f"A {task.status.value.lower()} task cannot be reassigned.")
    new = await _active_employee(db, data.employee_id)
    if new.id == task.assignee_id:
        raise ServiceError(409, "The task is already assigned to this person.")

    old_id, was_active = task.assignee_id, task.status in ACTIVE_STATES
    now = _now()
    for row in (await db.execute(select(TaskAssignment).where(TaskAssignment.task_id == task.id, TaskAssignment.is_current.is_(True)))).scalars():
        row.is_current, row.unassigned_at, row.reason = False, now, data.reason
    task.assignee_id = new.id
    task.assigned_by_id = user.employee_id or task.assigned_by_id
    previous = task.status
    if was_active:  # the new person must receive their own e-mail and acknowledge it
        task.status, task.acknowledged_at, task.started_at = TaskStatus.PENDING_VERIFICATION, None, None
        task.confidence_band = ConfidenceBand.HIGH
        _apply_manager_approval(task, user, data.reason or "Manager reassigned the task.", {"assignee", "assignment"})
    old_name = (await db.get(Employee, old_id)).full_name if old_id else "nobody"
    _record(db, task, TaskUpdateType.REASSIGNMENT, user,
            f"Reassigned from {old_name} to {new.full_name}." + (f" Reason: {data.reason}" if data.reason else ""), previous, task.status)
    if old_id:
        await notify(db, await user_id_for_employee(db, old_id), NotificationType.SYSTEM, f"Task reassigned: {task.title}",
                     f"This task is now assigned to {new.full_name}.", task.meeting_id, task.id)
    await audit(db, "task.reassigned", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip,
                details={"from": str(old_id) if old_id else None, "to": str(new.id)})
    await db.commit()
    queued = await enqueue("email.dispatch_task", str(task_id), False, True, queue="email") if task.status == TaskStatus.PENDING_VERIFICATION else True
    return await _reload(db, user, task_id), queued


async def resolve(db: AsyncSession, user: User, task_id: uuid.UUID, data: Resolve, ip: str | None) -> tuple[TaskRead, bool]:
    """A manager settles whatever was unclear (assignee, deadline) so the task can be assigned."""
    task = await _load(db, user, task_id)
    await _require_manage(db, user, task)
    if task.status != TaskStatus.NEEDS_CLARIFICATION:
        raise ServiceError(409, f"Only tasks that need clarification can be resolved (this one is {task.status.value}).")
    assignee_id = data.assignee_id or task.assignee_id
    if assignee_id is None:
        raise ServiceError(422, "Choose who this task is for (assignee_id).")
    assignee = await _active_employee(db, assignee_id)
    if data.deadline_date is not None and data.no_deadline:
        raise ServiceError(422, "Give either deadline_date or no_deadline, not both.")
    if data.deadline_date is not None:
        deadline = data.deadline_date
    elif data.no_deadline:
        deadline = None
    elif task.deadline_date is not None and not task.deadline_needs_clarification:
        deadline = task.deadline_date
    elif task.deadline_needs_clarification:
        raise ServiceError(422, f"The deadline was unclear ('{task.deadline_raw}'). Give deadline_date, or no_deadline=true.")
    else:
        deadline = None
    task.assignee_id, task.deadline_date, task.deadline_needs_clarification = assignee.id, deadline, False
    if data.no_deadline:
        # Do not let an unsupported original phrase leak into the assignment email as an unconfirmed deadline.
        task.deadline_raw = None
    if data.priority:
        task.priority = data.priority
    task.clarification_reason, task.status, task.confidence_band = None, TaskStatus.PENDING_VERIFICATION, ConfidenceBand.HIGH
    task.assigned_by_id = task.assigned_by_id or user.employee_id
    # Preserve the original AI field verdicts, but record the explicit manager override separately.
    # The dispatcher/safety-net can then distinguish a human-approved exception from auto-approval.
    resolved_fields = {"assignee", "scope", "assignment_kind", "acceptance", "evidence"}
    if task.deadline_raw or data.deadline_date is not None or data.no_deadline:
        resolved_fields.add("deadline")
    if data.priority is not None:
        resolved_fields.add("priority")
    _apply_manager_approval(task, user, data.note, resolved_fields)
    _record(db, task, TaskUpdateType.CLARIFICATION, user, data.note or f"Resolved: assigned to {assignee.full_name}, deadline {deadline or 'none'}.",
            TaskStatus.NEEDS_CLARIFICATION, TaskStatus.PENDING_VERIFICATION)
    await audit(db, "task.clarified", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip)
    await db.commit()
    queued = await enqueue("email.dispatch_task", str(task_id), False, True, queue="email")
    return await _reload(db, user, task_id), queued


async def send_assignment(db: AsyncSession, user: User, task_id: uuid.UUID, ip: str | None) -> tuple[TaskRead, bool]:
    """Approve and send (when automatic assignment is off) or retry a failed delivery. Safe to call repeatedly:
    the e-mail record is unique, so an already-sent assignment is never sent twice."""
    task = await _load(db, user, task_id)
    await _require_manage(db, user, task)
    if task.status != TaskStatus.PENDING_VERIFICATION:
        raise ServiceError(409, f"Only tasks waiting for verification can be sent (this one is {task.status.value}).")
    if task.assignee_id is None:
        raise ServiceError(422, "The task has no assignee. Use resolve or reassign first.")
    await _active_employee(db, task.assignee_id)
    task.confidence_band = ConfidenceBand.HIGH
    _apply_manager_approval(task, user, "Manager approved assignment delivery.", {"assignment"})
    await audit(db, "task.assignment_approved", actor_id=user.id, entity_type="task", entity_id=task.id, ip=ip)
    await db.commit()
    queued = await enqueue("email.dispatch_task", str(task_id), False, True, queue="email")
    return await _reload(db, user, task_id), queued
