"""Hash de contraseñas con Argon2id."""

import anyio
import anyio.to_thread
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

MIN_LENGTH = 12
MAX_LENGTH = 1024

_hasher = PasswordHasher()  # Argon2id con los parámetros recomendados por argon2-cffi
# Hash de una contraseña aleatoria para igualar el tiempo cuando el usuario no existe.
_DUMMY_HASH = _hasher.hash("rastro-dummy-password-for-timing")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verifica en tiempo similar exista o no el usuario (password_hash=None)."""
    target = password_hash or _DUMMY_HASH
    try:
        ok = _hasher.verify(target, password[:MAX_LENGTH])
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False
    return ok and password_hash is not None


# Argon2id usa CPU y 64 MiB por cálculo: se hace en hilos, como mucho HASH_CONCURRENCY a la vez,
# para no bloquear el event loop ni agotar la memoria con una ráfaga.
HASH_CONCURRENCY = 4
_limiter: anyio.CapacityLimiter | None = None


def _get_limiter() -> anyio.CapacityLimiter:
    global _limiter
    if _limiter is None:
        _limiter = anyio.CapacityLimiter(HASH_CONCURRENCY)
    return _limiter


async def hash_password_async(password: str) -> str:
    return await anyio.to_thread.run_sync(hash_password, password, limiter=_get_limiter())


async def verify_password_async(password_hash: str | None, password: str) -> bool:
    return await anyio.to_thread.run_sync(
        verify_password, password_hash, password, limiter=_get_limiter()
    )


def password_problem(password: str) -> str | None:
    if len(password) < MIN_LENGTH:
        return f"La contraseña debe tener al menos {MIN_LENGTH} caracteres"
    if len(password) > MAX_LENGTH:
        return f"La contraseña no puede pasar de {MAX_LENGTH} caracteres"
    if "\x00" in password:
        return "La contraseña contiene caracteres no válidos"
    return None
