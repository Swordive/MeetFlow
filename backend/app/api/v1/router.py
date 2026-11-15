from fastapi import APIRouter

from app.api.v1 import (
    admin, auth, decisions, departments, employees, health, integrations, live, meetings, notifications, projects, tasks, users,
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
api_router.include_router(notifications.router)
api_router.include_router(admin.router)
api_router.include_router(integrations.router)
# Stage 6: dashboard and analytics, history search
