import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification
from app.services.chat_integration_service import queue_notification_delivery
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
    """Add an in-app notification and subscribed chat outbox rows to the caller's transaction."""
    if user_id is None:
        return
    notification = Notification(id=uuid.uuid4(), user_id=user_id, type=type_, title=title, body=body, meeting_id=meeting_id, task_id=task_id)
    db.add(notification)
    await db.flush()
    # The chat outbox shares this transaction: either the in-app event and external deliveries both persist, or neither does.
    await queue_notification_delivery(db, notification)
