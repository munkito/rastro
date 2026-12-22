"""Login, logout, MFA y cambio de contraseña."""

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import select, text

from rastro_api.core.agents import tokens as agent_tokens
from rastro_api.core.audit.log import record
from rastro_api.core.auth import credentials, ratelimit, sessions, totp
from rastro_api.core.auth.deps import DB, CurrentUser, RedisDep, client_ip
from rastro_api.core.auth.passwords import hash_password_async, verify_password_async
from rastro_api.core.secrets.crypto import decrypt, encrypt
from rastro_api.db.models import User
from rastro_api.routers.common import master_key, user_out
from rastro_api.schemas import LoginIn, PasswordChangeIn, PasswordIn, TotpIn, UserOut
from rastro_api.settings import get_settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        sessions.COOKIE_NAME,
        token,
        max_age=min(s.session_ttl_seconds, s.session_max_age_seconds),
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/",
    )


async def _new_session(redis: RedisDep, user: User) -> str:
    s = get_settings()
    # `credential_version` es la leída con el hash y el MFA que se verificaron (F3)
    ttl, max_age = s.session_ttl_seconds, s.session_max_age_seconds
    return await sessions.create(redis, user.id, ttl, max_age, cv=user.credential_version)


async def _check_totp(
    db: DB,
    redis: RedisDep,
    user: User,
    code: str,
    ip: str,
    *,
    pending: str | None = None,
    reauth_status: int | None = None,
) -> None:
    """Paso TOTP con su propio límite: 5 fallos bloquean este paso 15 min.

    Lo usan el login (MFA activo), la activación de MFA (`pending`: secreto pendiente, cifrado)
    y la re-autenticación con MFA del alta de un token del MCP (`reauth_status`: el código de
    error y la auditoría `auth.reauth_failed`); comparten contador, anti-reutilización y
    auditoría de bloqueo.
    """
    uid = str(user.id)
    attempt = await ratelimit.totp_attempt(redis, uid)
    if attempt > ratelimit.TOTP_MAX_FAILURES:
        raise HTTPException(429, "rate_limited")
    secret = decrypt(master_key(), pending or user.mfa_secret or "", aad=uid.encode())
    if await totp.verify_once(redis, uid, secret, code):
        await ratelimit.totp_success(redis, uid)
        return
    if pending:
        record(db, actor=user.username, action="auth.mfa_enable_failed", details={"ip": ip})
    elif reauth_status is not None:
        record(
            db, actor=user.username, action="auth.reauth_failed", details={"ip": ip, "mfa": True}
        )
    else:
        record(db, actor=user.username, action="auth.login_failed", details={"ip": ip, "mfa": True})
    if attempt == ratelimit.TOTP_MAX_FAILURES:
        await ratelimit.totp_failed_lock(redis, uid)
        record(
            db,
            actor=user.username,
            action="auth.mfa_failed",
            details={"ip": ip, "failures": attempt, "locked_seconds": ratelimit.TOTP_LOCK_SECONDS},
        )
    await db.commit()
    raise HTTPException(reauth_status or (400 if pending else 401), "invalid_totp")


@router.post("/login", response_model=UserOut)
async def login(
    body: LoginIn, request: Request, response: Response, db: DB, redis: RedisDep
) -> UserOut:
    s = get_settings()
    ip = client_ip(request)
    # El intento se cuenta antes de la BD y del hash: una ráfaga no se cuela por una carrera.
    if await ratelimit.login_attempt(
        redis, body.username, ip, s.login_max_failures, s.login_window_seconds
    ):
        raise HTTPException(429, "rate_limited")
    user = await db.scalar(select(User).where(User.username == body.username[:64]))
    ok = await verify_password_async(user.password_hash if user else None, body.password)
    if not ok or user is None or user.disabled:
        # Un nombre inexistente no se guarda: puede ser una contraseña tecleada por error.
        actor = user.username if user else "unknown"
        record(db, actor=actor, action="auth.login_failed", details={"ip": ip})
        await db.commit()
        raise HTTPException(401, "invalid_credentials")
    if user.mfa_secret:
        if not body.totp:
            await ratelimit.login_release(redis, body.username, ip)
            record(db, actor=user.username, action="auth.login_mfa_required", details={"ip": ip})
            await db.commit()
            raise HTTPException(401, "mfa_required")
        await _check_totp(db, redis, user, body.totp, ip)
    # Rotación: cualquier cookie previa deja de valer y se emite un id nuevo.
    await sessions.destroy(redis, request.cookies.get(sessions.COOKIE_NAME))
    _set_cookie(response, await _new_session(redis, user))
    await ratelimit.login_success(redis, body.username, ip)
    record(db, actor=user.username, action="auth.login", details={"ip": ip})
    await db.commit()
    return user_out(user)


async def _reauth(
    request: Request, user: User, db: DB, redis: RedisDep, password: str, status: int
) -> None:
    """Comprueba la contraseña actual. 5 fallos en 5 min: se cierra esta sesión y luego 429.

    Las re-autenticaciones de un mismo usuario van de una en una (cerrojo de la transacción):
    el intento se cuenta antes de verificar, y sin el cerrojo varias contraseñas correctas a
    la vez llenaban el contador con intentos aún sin devolver y daban un 429 sin ningún fallo."""
    uid = str(user.id)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"reauth:{uid}"}
    )
    attempt = await ratelimit.reauth_attempt(redis, uid)
    if attempt > ratelimit.REAUTH_MAX_FAILURES:
        raise HTTPException(429, "rate_limited")
    if await verify_password_async(user.password_hash, password):
        await ratelimit.reauth_release(redis, uid)
        return
    details: dict[str, object] = {"ip": client_ip(request), "failures": attempt}
    if attempt >= ratelimit.REAUTH_MAX_FAILURES:
        await sessions.destroy(redis, request.cookies.get(sessions.COOKIE_NAME))
        details["session_closed"] = True
    record(db, actor=user.username, action="auth.reauth_failed", details=details)
    await db.commit()
    raise HTTPException(status, "invalid_credentials")


async def reauth_with_mfa(
    request: Request, user: User, db: DB, redis: RedisDep, password: str, code: str | None
) -> None:
    """Re-autenticación fuerte (alta de un token del MCP; F13 del escaneo
    CLAUDE-SECURITY-20261222-003033): la contraseña y, si el usuario tiene MFA, también un código
    TOTP, con el límite y la anti-reutilización del login. Errores 403: `invalid_credentials`,
    `mfa_required` (falta el código) o `invalid_totp`; 429 `rate_limited`."""
    await _reauth(request, user, db, redis, password, status=403)
    if not user.mfa_secret:
        return
    if not code:
        raise HTTPException(403, "mfa_required")
    await _check_totp(db, redis, user, code, client_ip(request), reauth_status=403)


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
async def mfa_setup(
    body: PasswordIn, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> dict[str, str]:
    if user.mfa_secret:
        # Una sesión robada no puede sustituir el MFA activo.
        raise HTTPException(409, "mfa_already_enabled")
    # Ni activarlo: sin la contraseña, quien robe la sesión no puede atar su propio TOTP.
    await _reauth(request, user, db, redis, body.password, status=401)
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
    await _check_totp(
        db, redis, user, body.totp, client_ip(request), pending=user.mfa_pending_secret
    )
    user.mfa_secret, user.mfa_pending_secret = user.mfa_pending_secret, None
    await credentials.bump(
        db, user
    )  # sesiones y tokens en vuelo con el estado viejo, fuera (F3, F4)
    record(db, actor=user.username, action="auth.mfa_enabled")
    # se cierran todas las sesiones: también los tokens del MCP (F7-02)
    await agent_tokens.revoke_all(db, user.id, actor=user.username, reason="sessions_closed")
    await db.commit()
    # Elevación de privilegios: se rota la sesión y se cierran las demás.
    old = request.cookies.get(sessions.COOKIE_NAME)
    await sessions.destroy_all(redis, user.id)
    await sessions.destroy(redis, old)
    _set_cookie(response, await _new_session(redis, user))


@router.post("/password", status_code=204)
async def change_password(
    body: PasswordChangeIn, request: Request, user: CurrentUser, db: DB, redis: RedisDep
) -> None:
    await _reauth(request, user, db, redis, body.current_password, status=400)
    user.password_hash = await hash_password_async(body.new_password)
    cv = await credentials.bump(
        db, user
    )  # logins y altas en vuelo con el hash viejo, fuera (F3, F4)
    record(db, actor=user.username, action="auth.password_changed")
    await agent_tokens.revoke_all(db, user.id, actor=user.username, reason="password_change")
    await db.commit()
    keep = request.cookies.get(sessions.COOKIE_NAME)
    await sessions.destroy_all(redis, user.id, keep=keep, cv=cv)
