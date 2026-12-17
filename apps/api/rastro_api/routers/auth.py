"""Login, logout, MFA y cambio de contraseña."""

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select

from rastro_api.core.audit.log import record
from rastro_api.core.auth import ratelimit, sessions, totp
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep, client_ip
from rastro_api.core.auth.passwords import hash_password, verify_password
from rastro_api.core.secrets.crypto import decrypt, encrypt
from rastro_api.db.models import User
from rastro_api.routers.common import master_key, user_out
from rastro_api.schemas import LoginIn, PasswordChangeIn, TotpIn, UserOut
from rastro_api.settings import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        sessions.COOKIE_NAME,
        token,
        max_age=s.session_ttl_seconds,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/",
    )


@router.post("/login", response_model=UserOut)
async def login(
    body: LoginIn, request: Request, response: Response, db: DB, redis: RedisDep
) -> UserOut:
    s = get_settings()
    ip = client_ip(request)
    if await ratelimit.is_blocked(redis, body.username, ip, s.login_max_failures):
        raise HTTPException(429, "rate_limited")
    user = await db.scalar(select(User).where(User.username == body.username[:64]))
    ok = verify_password(user.password_hash if user else None, body.password)
    if not ok or user is None or user.disabled:
        await ratelimit.record_failure(redis, body.username, ip, s.login_window_seconds)
        record(db, actor=body.username, action="auth.login_failed", details={"ip": ip})
        await db.commit()
        raise HTTPException(401, "invalid_credentials")
    if user.mfa_secret:
        if not body.totp:
            raise HTTPException(401, "mfa_required")
        secret = decrypt(master_key(), user.mfa_secret, aad=str(user.id).encode())
        if not await totp.verify_once(redis, str(user.id), secret, body.totp):
            await ratelimit.record_failure(redis, body.username, ip, s.login_window_seconds)
            record(
                db, actor=user.username, action="auth.login_failed", details={"ip": ip, "mfa": True}
            )
            await db.commit()
            raise HTTPException(401, "invalid_totp")
    # Rotación: cualquier cookie previa deja de valer y se emite un id nuevo.
    await sessions.destroy(redis, request.cookies.get(sessions.COOKIE_NAME))
    token = await sessions.create(redis, user.id, s.session_ttl_seconds)
    _set_cookie(response, token)
    await ratelimit.reset_user(redis, body.username)
    record(db, actor=user.username, action="auth.login", details={"ip": ip})
    await db.commit()
    return user_out(user)


@router.post("/logout", status_code=204)
async def logout(
    request: Request, response: Response, user: CurrentUser, db: DB, redis: RedisDep
) -> None:
    await sessions.destroy(redis, request.cookies.get(sessions.COOKIE_NAME))
    response.delete_cookie(sessions.COOKIE_NAME, path="/")
    record(db, actor=user.username, action="auth.logout")
    await db.commit()


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return user_out(user)


@router.post("/mfa/setup")
async def mfa_setup(user: CurrentUser, db: DB) -> dict[str, str]:
    if user.mfa_secret:
        # Una sesión robada no puede sustituir el MFA activo.
        raise HTTPException(409, "mfa_already_enabled")
    secret = totp.new_secret()
    user.mfa_pending_secret = encrypt(master_key(), secret, aad=str(user.id).encode())
    await db.commit()
    return {"secret": secret, "otpauth_uri": totp.provisioning_uri(secret, user.username)}


@router.post("/mfa/enable", status_code=204)
async def mfa_enable(
    body: TotpIn, request: Request, response: Response, user: CurrentUser, db: DB, redis: RedisDep
) -> None:
    if not user.mfa_pending_secret:
        raise HTTPException(400, "invalid_totp")
    secret = decrypt(master_key(), user.mfa_pending_secret, aad=str(user.id).encode())
    if not await totp.verify_once(redis, str(user.id), secret, body.totp):
        raise HTTPException(400, "invalid_totp")
    user.mfa_secret, user.mfa_pending_secret = user.mfa_pending_secret, None
    record(db, actor=user.username, action="auth.mfa_enabled")
    await db.commit()
    # Elevación de privilegios: se rota la sesión y se cierran las demás.
    old = request.cookies.get(sessions.COOKIE_NAME)
    await sessions.destroy_all(redis, user.id)
    await sessions.destroy(redis, old)
    _set_cookie(response, await sessions.create(redis, user.id, get_settings().session_ttl_seconds))


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChangeIn, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> None:
    if not verify_password(user.password_hash, body.current_password):
        raise HTTPException(400, "invalid_credentials")
    user.password_hash = hash_password(body.new_password)
    record(db, actor=user.username, action="auth.password_changed")
    await db.commit()
    await sessions.destroy_all(redis, user.id, keep=request.cookies.get(sessions.COOKIE_NAME))
