"""Claves de API de las fuentes desde la terminal (F2-08). Los secretos se piden con entrada oculta.

    python -m rastro_api.credentials_cli set <fuente> [--usuario NOMBRE] [--diaria N] [--mensual N]
    python -m rastro_api.credentials_cli list
    python -m rastro_api.credentials_cli delete <fuente> [--usuario NOMBRE]
    python -m rastro_api.credentials_cli rotate-master

Desde el host: `scripts/credenciales.py`, que ejecuta esto dentro del contenedor `api`.
"""

import argparse
import asyncio
import getpass
import re
import sys

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.audit.log import record
from rastro_api.core.machines import webhooks
from rastro_api.core.secrets import keys
from rastro_api.core.secrets.crypto import MasterKeyError, load_master_key
from rastro_api.core.transforms import remote_tokens
from rastro_api.db.base import get_db, init_engine
from rastro_api.db.models import User
from rastro_api.db.transform_models import ApiKey
from rastro_api.settings import get_settings

SOURCE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


async def _user(db: AsyncSession, username: str | None) -> User:
    stmt = (
        select(User).where(User.username == username)
        if username
        else select(User).where(User.role == "admin").order_by(User.created_at).limit(1)
    )
    user = await db.scalar(stmt)
    if user is None:
        raise SystemExit(f"No existe el usuario {username or '(ningún admin)'}")
    return user


async def _set(args: argparse.Namespace, secret: str) -> None:
    master = load_master_key(get_settings().master_key.get_secret_value())
    async for db in get_db():
        owner = await _user(db, args.usuario) if args.usuario else None
        admin = owner or await _user(db, None)
        row = await keys.store_key(
            db,
            master,
            source_id=args.fuente,
            secret=secret,
            created_by=admin.id,
            owner_user_id=owner.id if owner else None,
            daily_quota=args.diaria,
            monthly_quota=args.mensual,
        )
        record(
            db,
            actor="cli",
            actor_kind="system",
            action="api_key.stored",
            target=args.fuente,
            details={"key_id": str(row.id), "owner": args.usuario},
        )
        await db.commit()
    print(f"Clave de {args.fuente} guardada (cifrada).")


async def _list() -> None:
    async for db in get_db():
        for k in await keys.list_keys(db):
            owner = k["owner_user_id"] or "organización"
            quotas = f"diaria={k['daily_quota']} mensual={k['monthly_quota']}"
            print(f"{k['source_id']:<24} {owner:<38} {quotas}")


async def _delete(args: argparse.Namespace) -> None:
    async for db in get_db():
        owner = await _user(db, args.usuario) if args.usuario else None
        cond = ApiKey.owner_user_id == owner.id if owner else ApiKey.owner_user_id.is_(None)
        res = await db.execute(delete(ApiKey).where(ApiKey.source_id == args.fuente, cond))
        record(db, actor="cli", actor_kind="system", action="api_key.deleted", target=args.fuente)
        await db.commit()
    print("Borrada." if getattr(res, "rowcount", 0) else "No había clave.")


async def _rotate(new_b64: str) -> None:
    old = load_master_key(get_settings().master_key.get_secret_value())
    new = load_master_key(new_b64)
    async for db in get_db():
        n = await keys.rotate_master(db, old, new)
        tokens = await remote_tokens.rotate_master(db, old, new)
        hooks = await webhooks.rotate_master(db, old, new)
        record(
            db,
            actor="cli",
            actor_kind="system",
            action="api_key.master_rotated",
            details={"keys": n, "remote_tokens": tokens, "webhook_secrets": hooks},
        )
        await db.commit()
    print(
        f"{n} claves, {tokens} tokens de servidores remotos y {hooks} secretos de webhooks"
        " cifrados con la nueva clave."
    )
    print("Pon la nueva en RASTRO_MASTER_KEY (.env) y reinicia api y worker.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="credenciales")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("set", help="guarda o sustituye la clave de una fuente")
    s.add_argument("fuente")
    s.add_argument(
        "--usuario", help="clave propia de este usuario (por defecto, de la organización)"
    )
    s.add_argument("--diaria", type=int, help="cuota diaria de peticiones")
    s.add_argument("--mensual", type=int, help="cuota mensual de peticiones")
    d = sub.add_parser("delete", help="borra la clave de una fuente")
    d.add_argument("fuente")
    d.add_argument("--usuario")
    sub.add_parser("list", help="lista las claves (sin secretos)")
    sub.add_parser("rotate-master", help="vuelve a cifrar todas las claves con otra clave maestra")
    args = p.parse_args(argv)
    if getattr(args, "fuente", None) and not SOURCE_RE.match(args.fuente):
        p.error("fuente: minúsculas, dígitos y _ (como en package.yaml)")
    init_engine(get_settings().database_url)
    try:
        if args.cmd == "set":
            secret = getpass.getpass(f"Clave de {args.fuente} (no se muestra): ").strip()
            if not secret:
                p.error("la clave está vacía")
            asyncio.run(_set(args, secret))
        elif args.cmd == "list":
            asyncio.run(_list())
        elif args.cmd == "delete":
            asyncio.run(_delete(args))
        else:
            asyncio.run(_rotate(getpass.getpass("Nueva clave maestra en base64 (no se muestra): ")))
    except MasterKeyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
