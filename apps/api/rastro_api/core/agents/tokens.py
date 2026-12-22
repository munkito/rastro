"""Tokens personales del MCP (F7; F7-PLAN §1.1; docs/api/F7.md §1).

- Formato `rst_pat_` + 43 caracteres base64url (256 bits de `secrets`). Se muestra una vez.
- Se guarda solo el SHA-256 (índice único) y los 12 primeros caracteres. La búsqueda es por el
  hash en la BD: no se compara nada secreto en Python, así que no hay fugas por tiempo.
- Vale si no está revocado ni caducado, su usuario está activo, se creó después de la marca
  `valid_after:<uid>` que mueve el cierre de todas las sesiones y lleva la versión de
  credenciales actual del usuario (`core/auth/credentials.py`; F4 del escaneo
  CLAUDE-SECURITY-20261222-003033).
- `last_used_at` / `last_used_ip` se escriben como mucho una vez por minuto (marca en Redis).
- Ninguna función confirma la transacción: lo hace quien llama, junto con la auditoría.
"""

import hashlib
import re
import secrets
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.agents import requests
from rastro_api.core.agents.principal import Principal
from rastro_api.core.audit.log import record
from rastro_api.core.auth import sessions
from rastro_api.core.auth.ratelimit import ip_bucket
from rastro_api.db.agent_models import REVOKE_REASONS, TOKEN_SCOPES, AgentToken
from rastro_api.db.models import User
from rastro_api.settings import get_settings

TOKEN_PREFIX = "rst_pat_"  # noqa: S105  (prefijo público, no un secreto)
PREFIX_CHARS = 12
MAX_ACTIVE_PER_USER = 10
HISTORY_DAYS = 30  # la lista del usuario: los activos y los revocados o caducados de estos días…
HISTORY_MAX = 50  # …como mucho estos (F5 del escaneo CLAUDE-SECURITY-20261222-003033)
ALLOWED_DAYS = (7, 30, 90)
READ_ONLY_ROLES = ("viewer", "auditor")
LAST_USED_EVERY = 60  # segundos
_FORMAT = re.compile(r"rst_pat_[A-Za-z0-9_-]{43}")


class TokenError(Exception):
    """Petición de token no válida. `code` es el código de error de la API (docs/api/F7.md §3)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class CreatedToken:
    token: AgentToken
    raw: str = field(repr=False)  # el token en claro: solo para la respuesta de creación


def generate() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def is_well_formed(raw: str | None) -> bool:
    return raw is not None and _FORMAT.fullmatch(raw) is not None


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def status_of(token: AgentToken, now: datetime | None = None) -> str:
    """`revoked`, `expired` o `active` (docs/api/F7.md §1.1)."""
    if token.revoked_at is not None:
        return "revoked"
    if token.expires_at <= (now or datetime.now(UTC)):
        return "expired"
    return "active"


def _check_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 64 or any(unicodedata.category(c)[0] == "C" for c in name):
        raise TokenError("invalid_name")
    return name


async def create(db: AsyncSession, user: User, *, name: str, scope: str, days: int) -> CreatedToken:
    """Crea el token de `user` y audita `agent_token.created` (sin el token). La re-autenticación
    con la contraseña la hace la ruta antes de llamar. Errores: `TokenError` con `invalid_name`,
    `invalid_scope`, `scope_not_allowed`, `invalid_expiry`, `too_many_tokens` o
    `not_authenticated` (las credenciales de `user` cambiaron mientras tanto).

    La versión de credenciales se toma de `user` **al entrar**: es la que se cargó con el hash
    que la ruta acaba de verificar. Con la fila ya bloqueada se relee (`populate_existing`: sin
    él, el bloqueo no refresca un objeto que ya está en la sesión) y, si es otra, el alta se
    rechaza: un cambio de contraseña, MFA, rol o desactivación se confirmó en medio (F4)."""
    seen_version = user.credential_version
    name = _check_name(name)
    if scope not in TOKEN_SCOPES:
        raise TokenError("invalid_scope")
    if days not in ALLOWED_DAYS or days > get_settings().pat_max_days:
        raise TokenError("invalid_expiry")
    # el rol y el tope se leen con la fila del usuario bloqueada: dos altas a la vez no pasan de 10
    owner = await db.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if owner is None or owner.disabled:
        raise TokenError("not_found")
    if owner.credential_version != seen_version:
        raise TokenError("not_authenticated")
    if scope == "read_write" and owner.role in READ_ONLY_ROLES:
        raise TokenError("scope_not_allowed")
    now = datetime.now(UTC)
    active = await db.scalar(
        select(func.count())
        .select_from(AgentToken)
        .where(
            AgentToken.user_id == owner.id,
            AgentToken.revoked_at.is_(None),
            AgentToken.expires_at > now,
        )
    )
    if (active or 0) >= MAX_ACTIVE_PER_USER:
        raise TokenError("too_many_tokens")
    raw = generate()
    token = AgentToken(
        id=uuid.uuid4(),
        user_id=owner.id,
        name=name,
        prefix=raw[:PREFIX_CHARS],
        token_sha256=hash_token(raw),
        scope=scope,
        created_at=now,
        expires_at=now + timedelta(days=days),
        credential_version=owner.credential_version,
    )
    db.add(token)
    record(
        db,
        actor=owner.username,
        action="agent_token.created",
        target=str(token.id),
        details={
            "token_id": str(token.id),
            "name": name,
            "scope": scope,
            "expires_at": token.expires_at.isoformat(),
        },
    )
    await db.flush()
    return CreatedToken(token, raw)


async def authenticate(
    db: AsyncSession, redis: Redis, raw: str | None, *, ip: str | None = None
) -> Principal | None:
    """El `Principal` del token, o None si no vale (sin decir por qué). Un token mal formado
    no llega a la BD. Con `ip`, anota el uso (como mucho una vez por minuto; lo confirma quien
    llama)."""
    if not is_well_formed(raw):
        return None
    assert raw is not None
    row = (
        await db.execute(
            select(AgentToken, User)
            .join(User, User.id == AgentToken.user_id)
            .where(AgentToken.token_sha256 == hash_token(raw))
        )
    ).one_or_none()
    if row is None:
        return None
    token, user = row
    now = datetime.now(UTC)
    if status_of(token, now) != "active" or user.disabled:
        return None
    if token.credential_version != user.credential_version:
        return None
    mark = await sessions.valid_after_mark(redis, user.id)
    if mark is not None and token.created_at.timestamp() < mark:
        return None
    if ip is not None and await redis.set(
        f"agent_used:{token.id}", "1", ex=LAST_USED_EVERY, nx=True
    ):
        bucket = ip_bucket(ip)
        await db.execute(
            update(AgentToken)
            .where(AgentToken.id == token.id)
            .values(last_used_at=now, last_used_ip=bucket)
        )
        token.last_used_at, token.last_used_ip = now, bucket
    return Principal(user=user, token=token, scope=token.scope)


async def listed(db: AsyncSession, user_id: uuid.UUID) -> list[AgentToken]:
    """La lista del propio usuario (docs/api/F7.md §1.2), acotada: todos sus activos (como mucho
    `MAX_ACTIVE_PER_USER`) y, de los revocados o caducados, los de los últimos `HISTORY_DAYS`
    días, `HISTORY_MAX` como mucho. Los más recientes primero."""
    now = datetime.now(UTC)
    since = now - timedelta(days=HISTORY_DAYS)
    order = (AgentToken.created_at.desc(), AgentToken.id.desc())
    mine = AgentToken.user_id == user_id
    active = await db.scalars(
        select(AgentToken)
        .where(mine, AgentToken.revoked_at.is_(None), AgentToken.expires_at > now)
        .order_by(*order)
        .limit(MAX_ACTIVE_PER_USER)
    )
    recent = await db.scalars(
        select(AgentToken)
        .where(
            mine,
            or_(
                AgentToken.revoked_at >= since,
                and_(
                    AgentToken.revoked_at.is_(None),
                    AgentToken.expires_at <= now,
                    AgentToken.expires_at >= since,
                ),
            ),
        )
        .order_by(*order)
        .limit(HISTORY_MAX)
    )
    rows = [*active.all(), *recent.all()]
    return sorted(rows, key=lambda t: (t.created_at, t.id), reverse=True)


async def revoke(
    db: AsyncSession, token: AgentToken, *, actor: str, reason: str, actor_kind: str = "user"
) -> bool:
    """Revoca el token (no lo borra), cancela sus pendientes y audita `agent_token.revoked`.
    False si ya estaba revocado. `reason` es uno de `REVOKE_REASONS` (si no, ValueError)."""
    if reason not in REVOKE_REASONS:
        raise ValueError(f"motivo de revocación desconocido: {reason!r}")
    if token.revoked_at is not None:
        return False
    now = datetime.now(UTC)
    token.revoked_at, token.revoked_reason = now, reason
    cancelled = await requests.cancel_pending(db, token.id, actor=actor, actor_kind=actor_kind)
    record(
        db,
        actor=actor,
        actor_kind=actor_kind,
        action="agent_token.revoked",
        target=str(token.id),
        details={
            "token_id": str(token.id),
            "name": token.name,
            "reason": reason,
            "cancelled_requests": cancelled,
        },
    )
    await db.flush()
    return True


async def revoke_all(
    db: AsyncSession, user_id: uuid.UUID, *, actor: str, reason: str, actor_kind: str = "user"
) -> int:
    """Revoca todos los tokens activos del usuario (cambio de contraseña, usuario desactivado,
    cierre de todas las sesiones). Devuelve cuántos."""
    now = datetime.now(UTC)
    active = (
        await db.scalars(
            select(AgentToken)
            .where(
                AgentToken.user_id == user_id,
                AgentToken.revoked_at.is_(None),
                AgentToken.expires_at > now,
            )
            .order_by(AgentToken.created_at)
            .with_for_update()
        )
    ).all()
    for token in active:
        await revoke(db, token, actor=actor, reason=reason, actor_kind=actor_kind)
    return len(active)
