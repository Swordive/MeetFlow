from fastapi import APIRouter, Depends, Request, status

from app.dependencies import AppSettings, CurrentUser, DbSession
from app.models import Employee
from app.schemas.auth import (
    EmailRequest,
    LoginRequest,
    MeResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPair,
    TokenRequest,
    UserRead,
)
from app.schemas.common import Message
from app.schemas.employee import EmployeeRead
from app.services import auth_service
from app.utils.rate_limit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])
limited = Depends(rate_limit("auth"))


def _ip(request: Request) -> str | None:
    # Behind a reverse proxy, configure uvicorn --proxy-headers so this is the real client IP.
    return request.client.host if request.client else None


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED, dependencies=[limited])
async def register(body: RegisterRequest, request: Request, db: DbSession, settings: AppSettings):
    return await auth_service.register(db, settings, body.email, body.password, _ip(request))


@router.post("/login", response_model=TokenPair, dependencies=[limited])
async def login(body: LoginRequest, request: Request, db: DbSession, settings: AppSettings):
    return await auth_service.login(
        db, settings, body.email, body.password, _ip(request), request.headers.get("user-agent")
    )


@router.post("/refresh", response_model=TokenPair, dependencies=[limited])
async def refresh(body: RefreshRequest, request: Request, db: DbSession, settings: AppSettings):
    return await auth_service.refresh(
        db, settings, body.refresh_token, _ip(request), request.headers.get("user-agent")
    )


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(body: RefreshRequest, request: Request, db: DbSession):
    await auth_service.logout(db, body.refresh_token, _ip(request))


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser, db: DbSession):
    employee = await db.get(Employee, user.employee_id) if user.employee_id else None
    data = MeResponse.model_validate(user)
    if employee is not None and employee.deleted_at is None:
        data.employee = EmployeeRead.model_validate(employee)
    return data


@router.post("/verify-email", response_model=Message, dependencies=[limited])
async def verify_email(body: TokenRequest, db: DbSession):
    await auth_service.verify_email(db, body.token)
    return Message(message="Email verified. You can now log in.")


@router.post("/resend-verification", response_model=Message, dependencies=[limited])
async def resend_verification(body: EmailRequest, db: DbSession, settings: AppSettings):
    await auth_service.resend_verification(db, settings, body.email)
    return Message(message="If that account needs verification, a new link has been sent.")


@router.post("/forgot-password", response_model=Message, dependencies=[limited])
async def forgot_password(body: EmailRequest, request: Request, db: DbSession, settings: AppSettings):
    await auth_service.forgot_password(db, settings, body.email, _ip(request))
    return Message(message="If that account exists, a reset link has been sent.")


@router.post("/reset-password", response_model=Message, dependencies=[limited])
async def reset_password(body: ResetPasswordRequest, request: Request, db: DbSession):
    await auth_service.reset_password(db, body.token, body.new_password, _ip(request))
    return Message(message="Password updated. Please log in again.")
