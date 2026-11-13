import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification
from app.models.enums import NotificationType


async def notify(
    db: AsyncSession,
    user_id: uuid.UUID | None,
    type_: NotificationType,
    title: str,
    body: str | None = None,
    meeting_id: uuid.UUID | None = None,
    task_id: uuid.UUID | None = None,
) -> None:
    """In-app notification, added to the caller's transaction. Stage 5 adds e-mail delivery on top."""
    if user_id is None:
        return
    db.add(Notification(user_id=user_id, type=type_, title=title, body=body, meeting_id=meeting_id, task_id=task_id))
