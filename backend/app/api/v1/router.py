from fastapi import APIRouter

from app.api.v1 import (
    admin, auth, calendar_api, dashboard, decisions, departments, employees, events, health, history, integrations, live, meetings, notifications,
    livekit_webhook, projects, public, rooms, search, tasks, task_exports, users,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(employees.router)
api_router.include_router(departments.router)
api_router.include_router(projects.router)
api_router.include_router(meetings.router)
api_router.include_router(live.router)
api_router.include_router(decisions.router)
api_router.include_router(tasks.router)
api_router.include_router(task_exports.router)
api_router.include_router(calendar_api.router)
api_router.include_router(notifications.router)
api_router.include_router(admin.router)
api_router.include_router(integrations.router)
# Stage 7: product APIs
api_router.include_router(search.router)
api_router.include_router(history.router)
api_router.include_router(dashboard.router)
api_router.include_router(public.router)
api_router.include_router(events.router)
# Stage 8: native meeting rooms
api_router.include_router(rooms.router)
api_router.include_router(rooms.meetings_router)
api_router.include_router(rooms.admin_router)
api_router.include_router(livekit_webhook.router)
