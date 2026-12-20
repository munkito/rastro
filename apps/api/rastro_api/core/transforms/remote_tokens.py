"""Token de un servidor remoto, cifrado con la clave maestra como las claves de API (F6 · E3).

AES-256-GCM con el id de la fila como dato asociado: el texto cifrado no vale en otra fila.
Nada de este módulo registra el token; solo `decrypt_token` lo devuelve (worker y lectura del
manifiesto).
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.secrets.crypto import decrypt, encrypt
from rastro_api.db.remote_models import RemoteServer


def _aad(row: RemoteServer) -> bytes:
    return f"remote_server:{row.id}".encode()


def set_token(master: bytes, row: RemoteServer, token: str) -> None:
    """Cifra y guarda el token en la fila (que ya debe tener id)."""
    if not token:
        raise ValueError("el token está vacío")
    row.token_enc = encrypt(master, token, _aad(row))


def decrypt_token(master: bytes, row: RemoteServer) -> str:
    """El token en claro; "" si el servidor no tiene (solo TRX, F6 · E4)."""
    if not row.token_enc:
        return ""
    return decrypt(master, row.token_enc, _aad(row))


async def rotate_master(db: AsyncSession, old: bytes, new: bytes) -> int:
    """Vuelve a cifrar los tokens con `new`. Todo o nada, como `keys.rotate_master`."""
    rows = (await db.scalars(select(RemoteServer).with_for_update())).all()
    plain = [(r, decrypt_token(old, r)) for r in rows if r.token_enc]  # TRX sin token: ""
    for r, token in plain:
        set_token(new, r, token)
    await db.flush()
    return len(plain)
