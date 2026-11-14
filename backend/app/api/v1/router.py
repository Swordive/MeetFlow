from fastapi import APIRouter

from app.api.v1 import auth, decisions, departments, employees, health, live, meetings, projects, users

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
# Stage 5+: task management, email, reminders; Stage 6: dashboard, admin
