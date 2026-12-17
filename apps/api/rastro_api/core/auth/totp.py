"""TOTP (RFC 6238) con protección contra reutilización del mismo código."""

import time

import pyotp
from redis.asyncio import Redis

STEP = 30
VALID_WINDOW = 1  # acepta el paso anterior y el siguiente por desfase de reloj


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, username: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=username, issuer_name="Rastro")


def matching_step(secret: str, code: str, now: float | None = None) -> int | None:
    """Devuelve el paso temporal que coincide con el código, o None."""
    if not code.isdigit() or len(code) != 6:
        return None
    totp = pyotp.TOTP(secret)
    t = time.time() if now is None else now
    current = int(t // STEP)
    for offset in range(-VALID_WINDOW, VALID_WINDOW + 1):
        step = current + offset
        if pyotp.utils.strings_equal(totp.at(step * STEP), code):
            return step
    return None


async def verify_once(redis: Redis, user_id: str, secret: str, code: str) -> bool:
    """Valida el código y lo marca como usado; un mismo paso no vale dos veces."""
    step = matching_step(secret, code)
    if step is None:
        return False
    key = f"totp_used:{user_id}:{step}"
    first_use = await redis.set(key, "1", nx=True, ex=STEP * (2 * VALID_WINDOW + 2))
    return bool(first_use)
