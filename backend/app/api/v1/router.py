from fastapi import APIRouter

from app.api.v1 import auth, departments, employees, health, projects, users

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(employees.router)
api_router.include_router(departments.router)
api_router.include_router(projects.router)
# Stage 3+: meetings, transcripts, decisions, tasks, notifications, dashboard, admin
