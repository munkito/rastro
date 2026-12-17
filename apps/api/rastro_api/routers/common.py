"""Utilidades compartidas por los routers."""

from rastro_api.core.secrets.crypto import load_master_key
from rastro_api.db.models import User
from rastro_api.schemas import UserOut
from rastro_api.settings import get_settings


def master_key() -> bytes:
    return load_master_key(get_settings().master_key.get_secret_value())


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        mfa_enabled=user.mfa_secret is not None,
        locale=user.locale,
        disabled=user.disabled,
        created_at=user.created_at,
    )
