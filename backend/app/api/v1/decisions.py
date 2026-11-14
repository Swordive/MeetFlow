import uuid

from fastapi import APIRouter

from app.dependencies import CurrentUser, DbSession
from app.schemas.outputs import DecisionRead
from app.services import meeting_outputs_service

router = APIRouter(prefix="/decisions", tags=["decisions"])


@router.get("/{decision_id}", response_model=DecisionRead)
async def get_decision(decision_id: uuid.UUID, db: DbSession, user: CurrentUser):
    return await meeting_outputs_service.get_decision(db, user, decision_id)
