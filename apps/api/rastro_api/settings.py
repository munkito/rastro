"""Configuración leída de variables de entorno (ver .env.example)."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", extra="ignore")

    database_url: str = Field(alias="DATABASE_URL")
    redis_url: str = Field(alias="REDIS_URL")
    master_key: SecretStr = Field(alias="RASTRO_MASTER_KEY")
    public_url: str = Field(default="https://localhost", alias="RASTRO_PUBLIC_URL")
    session_ttl_seconds: int = Field(default=12 * 3600, alias="RASTRO_SESSION_TTL")
    session_max_age_seconds: int = Field(default=7 * 24 * 3600, alias="RASTRO_SESSION_MAX_AGE")
    cookie_secure: bool = Field(default=True, alias="RASTRO_COOKIE_SECURE")
    login_max_failures: int = Field(default=10, alias="RASTRO_LOGIN_MAX_FAILURES")
    login_window_seconds: int = Field(default=300, alias="RASTRO_LOGIN_WINDOW")
    bootstrap_admin_user: str | None = Field(default=None, alias="RASTRO_BOOTSTRAP_ADMIN_USER")
    bootstrap_admin_password: SecretStr | None = Field(
        default=None, alias="RASTRO_BOOTSTRAP_ADMIN_PASSWORD"
    )
    trust_proxy: bool = Field(default=False, alias="RASTRO_TRUST_PROXY")
    max_body_bytes: int = Field(default=1_048_576, alias="RASTRO_MAX_BODY_BYTES")
    import_max_bytes: int = Field(default=50 * 1024 * 1024, alias="RASTRO_IMPORT_MAX_BYTES")
    plugins_dir: str | None = Field(default=None, alias="RASTRO_PLUGINS_DIR")
    log_level: str = Field(default="INFO", alias="RASTRO_LOG_LEVEL")
    # rangos privados que el admin permite a los transforms (F2-11), separados por comas
    egress_allow_raw: str = Field(default="", alias="RASTRO_EGRESS_ALLOW")
    # solo para el E2E (docker-compose.e2e.yml): toda fuente se pide a este servidor simulado
    source_stub: str | None = Field(default=None, alias="RASTRO_SOURCE_STUB")
    # paquetes instalables (F6 · E5): claves públicas Ed25519 de confianza (base64, por comas),
    # tope del .zip y cada cuántos segundos la API y el worker miran si el catálogo cambió
    package_trusted_keys_raw: str = Field(default="", alias="RASTRO_PACKAGE_TRUSTED_KEYS")
    package_max_bytes: int = Field(default=5 * 1024 * 1024, alias="RASTRO_PACKAGE_MAX_BYTES")
    catalog_check_seconds: float = Field(default=2.0, alias="RASTRO_CATALOG_CHECK_SECONDS")

    @property
    def egress_allow(self) -> list[str]:
        return [p.strip() for p in self.egress_allow_raw.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
