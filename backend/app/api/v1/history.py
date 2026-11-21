import uuid

from fastapi import APIRouter

from app.dependencies import CurrentUser, DbSession, Paging
from app.schemas.common import Page
from app.schemas.stage7 import AssignmentHistoryItem
from app.services import search_service

router = APIRouter(prefix="/employees", tags=["history"])


@router.get("/{employee_id}/assignments", response_model=Page[AssignmentHistoryItem])
async def assignment_history(employee_id: uuid.UUID, db: DbSession, user: CurrentUser, paging: Paging):
    """Every task ever assigned to this employee (newest first), including ones later reassigned.
    Employees see their own; managers see their team's; administrators see all."""
    items, total = await search_service.employee_assignment_history(db, user, employee_id, paging.offset, paging.page_size)
    return Page(items=items, total=total, page=paging.page, page_size=paging.page_size)
