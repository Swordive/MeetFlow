from urllib.parse import urlencode

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.dependencies import AppSettings, CurrentUser, DbSession
from app.models import Employee
from app.schemas.auth import (
    AccountDeletionRequest,
    EmailRequest,
    LoginClaimRequest,
    LoginMfaPending,
    LoginMfaVerifyRequest,
    LoginPending,
    LoginRequest,
    MeResponse,
    OAuthExchangeRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    TokenPair,
    TotpDisableRequest,
    TotpPasswordRequest,
    TotpRecoveryCodesResponse,
    TotpSetupResponse,
    TotpStatusResponse,
    TotpVerifyRequest,
    VerifyEmailRequest,
    UserRead,
)
from app.schemas.common import Message
from app.schemas.employee import EmployeeRead
from app.integrations.oauth_logic import login_error_page
from app.services import auth_service, oauth_login_service, privacy_service, totp_service
from app.services.login_approval_logic import confirm_page, result_page
from app.services.errors import ServiceError
from app.utils.rate_limit import rate_limit

router = APIRouter(prefix="/auth", tags=["auth"])
limited = Depends(rate_limit("auth"))
# The front end polls /login/claim every few seconds while the person opens the email, so it gets its own, higher limit.
claim_limited = Depends(rate_limit("login-claim", per_minute=60))


def _ip(request: Request) -> str | None:
    # Behind a reverse proxy, configure uvicorn --proxy-headers so this is the real client IP.
    return request.client.host if request.client else None


@router.post("/register", response_model=UserRead, status_code=status.HTTP_201_CREATED, dependencies=[limited])
async def register(body: RegisterRequest, request: Request, db: DbSession, settings: AppSettings):
    return await auth_service.register(db, settings, body.email, body.password, _ip(request))


@router.post("/login", response_model=TokenPair | LoginPending | LoginMfaPending, dependencies=[limited])
async def login(body: LoginRequest, request: Request, db: DbSession, settings: AppSettings):
    """Returns tokens directly, or a 202 challenge when TOTP/email approval is required.
    Complete TOTP at POST /auth/login/2fa; if email approval is then requested, approve the email link
    and finish at POST /auth/login/claim."""
    result = await auth_service.login(
        db, settings, body.email, body.password, _ip(request), request.headers.get("user-agent")
    )
    if "access_token" not in result:
        return JSONResponse(result, status_code=status.HTTP_202_ACCEPTED)
    return result


@router.post("/login/2fa", response_model=TokenPair | LoginPending, dependencies=[limited])
async def login_two_factor(body: LoginMfaVerifyRequest, request: Request, db: DbSession, settings: AppSettings):
    """Complete a password or Google/Microsoft sign-in with a TOTP or one-time recovery code."""
    result = await auth_service.verify_totp_login(
        db, settings, body.challenge_id, body.code, _ip(request), request.headers.get("user-agent")
    )
    if "access_token" not in result:
        return JSONResponse(result, status_code=status.HTTP_202_ACCEPTED)
    return result


@router.post("/login/claim", response_model=TokenPair, dependencies=[claim_limited])
async def login_claim(body: LoginClaimRequest, request: Request, db: DbSession, settings: AppSettings):
    """Swap the login_id from POST /auth/login for the tokens, once the emailed link has been approved (409 until then)."""
    return await auth_service.claim_login(db, settings, body.login_id, _ip(request), request.headers.get("user-agent"))


@router.get("/login/approve", response_class=HTMLResponse, include_in_schema=False, dependencies=[limited])
async def login_approve_page(request: Request, token: str, settings: AppSettings):
    """The link in the email. It only shows a button: opening it must not approve anything by itself."""
    return HTMLResponse(confirm_page(str(request.url.path), token, settings.frontend_base_url), headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/login/approve", response_class=HTMLResponse, include_in_schema=False, dependencies=[limited])
async def login_approve(settings: AppSettings, token: Annotated[str, Form()]):
    ok = await auth_service.approve_login(settings, token)
    page = result_page(True, "Your sign-in has been approved. Return to the MeetFlow tab to finish logging in.", settings.frontend_base_url) if ok else \
        result_page(False, "This link has expired or was already used. Return to MeetFlow and sign in again to request a new link.", settings.frontend_base_url)
    return HTMLResponse(page, status_code=200 if ok else 400, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


@router.post("/token", response_model=TokenPair | LoginPending | LoginMfaPending, dependencies=[limited])
async def token(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, db: DbSession, settings: AppSettings):
    """Swagger password-form equivalent of /auth/login. If TOTP is enabled, use /auth/login and /auth/login/2fa
    instead, then paste the returned access token into Swagger's HTTPBearer Authorize field. Not available while email approval is on."""
    if settings.login_email_approval:
        raise ServiceError(403, "Login needs e-mail approval: use POST /auth/login, press Approve in the email, "
                                "then POST /auth/login/claim and paste the access_token into Authorize (HTTPBearer).")
    result = await auth_service.login(
        db, settings, form.username, form.password, _ip(request), request.headers.get("user-agent")
    )
    if "access_token" not in result:
        return JSONResponse(result, status_code=status.HTTP_202_ACCEPTED)
    return result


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


@router.get("/2fa/status", response_model=TotpStatusResponse)
async def totp_status(user: CurrentUser):
    return await totp_service.status(user)


@router.post("/2fa/setup", response_model=TotpSetupResponse, dependencies=[limited])
async def totp_setup(body: TotpPasswordRequest, request: Request, user: CurrentUser, db: DbSession, settings: AppSettings):
    """Begin enrollment. The plaintext secret is returned once; only its encrypted form is stored."""
    return await totp_service.begin_enrollment(db, settings, user, body.password, _ip(request))


@router.post("/2fa/enable", response_model=TotpRecoveryCodesResponse, dependencies=[limited])
async def totp_enable(body: TotpVerifyRequest, request: Request, user: CurrentUser, db: DbSession, settings: AppSettings):
    """Confirm the authenticator code and return one-time recovery codes."""
    return await totp_service.confirm_enrollment(db, settings, user, body.code, _ip(request))


@router.post("/2fa/disable", status_code=status.HTTP_204_NO_CONTENT, dependencies=[limited])
async def totp_disable(body: TotpDisableRequest, request: Request, user: CurrentUser, db: DbSession, settings: AppSettings):
    await totp_service.disable(db, settings, user, body.password, body.code, _ip(request))


@router.post("/2fa/recovery-codes/regenerate", response_model=TotpRecoveryCodesResponse, dependencies=[limited])
async def totp_regenerate_recovery_codes(body: TotpDisableRequest, request: Request, user: CurrentUser, db: DbSession, settings: AppSettings):
    return await totp_service.regenerate_recovery_codes(db, settings, user, body.password, body.code, _ip(request))


@router.get("/account/export", dependencies=[limited])
async def export_account_data(user: CurrentUser, db: DbSession):
    """Download a JSON export of the account profile and directly authored records."""
    return await privacy_service.export_account_data(db, user)


@router.delete("/account", status_code=status.HTTP_204_NO_CONTENT, dependencies=[limited])
async def delete_account(body: AccountDeletionRequest, request: Request, user: CurrentUser, db: DbSession):
    """Anonymise this login account while retaining organisational meeting/task history."""
    if body.confirmation != "DELETE MY ACCOUNT":
        raise ServiceError(422, "Confirmation must be exactly: DELETE MY ACCOUNT.")
    await privacy_service.delete_account(db, user, _ip(request))


@router.post("/verify-email", response_model=Message, dependencies=[limited])
async def verify_email(body: VerifyEmailRequest, db: DbSession, settings: AppSettings):
    """Send {"email", "code"}: the 6-digit code from the verification email."""
    await auth_service.verify_email_code(db, settings, body.email, body.code)
    return Message(message="Email verified. You can now log in.")


@router.post("/resend-verification", response_model=Message, dependencies=[limited])
async def resend_verification(body: EmailRequest, db: DbSession, settings: AppSettings):
    await auth_service.resend_verification(db, settings, body.email)
    return Message(message="If that account needs verification, a new code has been sent.")


@router.post("/forgot-password", response_model=Message, dependencies=[limited])
async def forgot_password(body: EmailRequest, request: Request, db: DbSession, settings: AppSettings):
    await auth_service.forgot_password(db, settings, body.email, _ip(request))
    return Message(message="If that account exists, a reset code has been sent.")


@router.post("/reset-password", response_model=Message, dependencies=[limited])
async def reset_password(body: ResetPasswordRequest, request: Request, db: DbSession, settings: AppSettings):
    """Send {"email", "code", "new_password"}: the 6-digit code from the reset email."""
    await auth_service.reset_password_with_code(db, settings, body.email, body.code, body.new_password, _ip(request))
    return Message(message="Password updated. Please log in again.")


# ---------- sign in with Google / Microsoft ----------
@router.get("/oauth/{provider}/start", dependencies=[limited])
async def oauth_start(provider: str, settings: AppSettings):
    """Open this in the browser (provider: google or microsoft). It sends you to the provider's sign-in page."""
    url, nonce = await oauth_login_service.start(settings, provider)
    response = RedirectResponse(url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        oauth_login_service.cookie_name(provider), nonce, max_age=600, httponly=True, samesite="lax",
        secure=settings.is_production or settings.frontend_base_url.startswith("https://"),
        path=oauth_login_service.cookie_path(settings),
    )
    return response


@router.get("/oauth/{provider}/callback", response_class=HTMLResponse, include_in_schema=False, dependencies=[limited])
async def oauth_callback(
    provider: str, request: Request, db: DbSession, settings: AppSettings,
    code: str | None = None, state: str | None = None, error: str | None = None,
):
    headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
    try:
        if error or not code or not state:
            raise ServiceError(400, f"The provider did not complete the sign-in ({error or 'missing code'}).")
        one_time = await oauth_login_service.complete(
            db, settings, provider, code, state, request.cookies.get(oauth_login_service.cookie_name(provider)), _ip(request))
    except ServiceError as exc:
        response = HTMLResponse(login_error_page(exc.detail), status_code=exc.status_code, headers=headers)
    else:
        response = RedirectResponse(f"{settings.frontend_base_url}/auth/callback?{urlencode({'code': one_time})}",
                                    status_code=status.HTTP_302_FOUND, headers=headers)
    response.delete_cookie(oauth_login_service.cookie_name(provider), path=oauth_login_service.cookie_path(settings),
                           secure=settings.is_production or settings.frontend_base_url.startswith("https://"),
                           httponly=True, samesite="lax")
    return response


@router.post("/oauth/exchange", response_model=TokenPair | LoginMfaPending, dependencies=[limited])
async def oauth_exchange(body: OAuthExchangeRequest, request: Request, db: DbSession, settings: AppSettings):
    """Swap the one-time code from the front-end redirect for the normal access and refresh tokens."""
    result = await oauth_login_service.exchange(db, settings, body.code, _ip(request), request.headers.get("user-agent"))
    if "access_token" not in result:
        return JSONResponse(result, status_code=status.HTTP_202_ACCEPTED)
    return result
