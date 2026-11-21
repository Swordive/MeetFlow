from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import CurrentUser, DbSession, RequireManager
from app.schemas.stage7 import Analytics, AttentionResponse, MyDashboard
from app.services import attention_service, dashboard_service

router = APIRouter(tags=["dashboard"])


@router.get("/dashboard", response_model=MyDashboard)
async def my_dashboard(db: DbSession, user: CurrentUser):
    """Your own workload at a glance: open, overdue, due soon, waiting for acknowledgement, upcoming tasks, recent meetings."""
    return await dashboard_service.my_dashboard(db, user)


@router.get("/dashboard/analytics", response_model=Analytics, dependencies=[RequireManager])
async def analytics(db: DbSession, user: CurrentUser, days: Annotated[int, Query(ge=1, le=365, description="Window for 'created' and 'completed' counts")] = 30):
    """Meetings processed, tasks by status, overdue, per employee and department, average completion time,
    processing failures and (administrators only) e-mail delivery. Managers see their team; administrators see everything."""
    return await dashboard_service.analytics(db, user, days)


@router.get("/attention", response_model=AttentionResponse)
async def attention(db: DbSession, user: CurrentUser, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    """What needs action next, most urgent first. Managers: failed meetings, failing e-mails, overdue and flagged tasks,
    unidentified speakers, decisions the AI could not verify. Employees: tasks to acknowledge, overdue or due soon."""
    return await attention_service.attention_queue(db, user, limit)
