from typing import Annotated

from fastapi import APIRouter, Query

from app.dependencies import AppSettings, CurrentUser, DbSession
from app.schemas.stage7 import AskResponse, SearchResponse
from app.services import search_service

router = APIRouter(prefix="/search", tags=["search"])
ALL_TYPES = "meetings,transcript,decisions,tasks"


@router.get("", response_model=SearchResponse)
async def search(
    db: DbSession, user: CurrentUser,
    q: Annotated[str, Query(min_length=2, max_length=100, description="Text to find")],
    types: Annotated[str, Query(description=f"Comma-separated subset of: {ALL_TYPES}")] = ALL_TYPES,
    limit: Annotated[int, Query(ge=1, le=50, description="Maximum hits per type")] = 10,
):
    """Plain text search over meetings, transcript lines, decisions and tasks you are allowed to see."""
    chosen = {t.strip() for t in types.split(",") if t.strip()} & set(ALL_TYPES.split(","))
    return await search_service.global_search(db, user, q, limit, chosen or set(ALL_TYPES.split(",")))


@router.get("/ask", response_model=AskResponse)
async def ask(
    db: DbSession, settings: AppSettings, user: CurrentUser,
    question: Annotated[str, Query(min_length=3, max_length=300, examples=["overdue tasks assigned to Rahul Verma"])],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    """Ask in plain English, e.g. "my pending tasks this week", "decisions from last month about the supplier",
    "tasks assigned to Priya". The reply says how the question was understood. If a name matches several people
    nothing is guessed: the candidates are returned instead. No AI model is involved, only database filters."""
    return await search_service.ask(db, settings, user, question, limit)
