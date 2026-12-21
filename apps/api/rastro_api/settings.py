"""Configuración leída de variables de entorno (ver .env.example)."""

import ipaddress
from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Redes desde las que se acepta `X-Forwarded-For` con RASTRO_TRUST_PROXY: por defecto, los rangos
# privados de Docker (la red de Caddy). En producción conviene acotarla a la subred de Caddy.
# Decidido por Claude; revisable.
DEFAULT_TRUSTED_PROXIES = "172.16.0.0/12,10.0.0.0/8,192.168.0.0/16"

IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network


def parse_networks(raw: str) -> tuple[IPNetwork, ...]:
    """Redes (o IPs sueltas) separadas por comas; ValueError si alguna no vale."""
    return tuple(ipaddress.ip_network(p.strip(), strict=False) for p in raw.split(",") if p.strip())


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
    # con trust_proxy, `X-Forwarded-For` solo vale si el peer TCP está en estas redes (F52)
    trusted_proxies_raw: str = Field(
        default=DEFAULT_TRUSTED_PROXIES, alias="RASTRO_TRUSTED_PROXIES"
    )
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
    # machines (F5): interruptores del despliegue (`off` manda sobre los del admin), tope de
    # entradas de triggers por grafo y hora, y cada cuántos segundos corre el barrido del worker
    machine_triggers: bool = Field(default=True, alias="RASTRO_MACHINE_TRIGGERS")
    machine_schedules: bool = Field(default=True, alias="RASTRO_MACHINE_SCHEDULES")
    trigger_max_per_hour: int = Field(
        default=200, ge=1, le=100_000, alias="RASTRO_TRIGGER_MAX_PER_HOUR"
    )
    machine_tick_seconds: float = Field(
        default=15.0, gt=0, le=3600, alias="RASTRO_MACHINE_TICK_SECONDS"
    )
    # servidor MCP (F7; F7-PLAN §1.2 y §1.6). Apagado por defecto: sin él no hay ruta /mcp
    mcp_enabled: bool = Field(default=False, alias="RASTRO_MCP_ENABLED")
    # orígenes (`Origin`) admitidos en /mcp, por comas; vacía: ninguno (Claude Code no lo manda)
    mcp_allowed_origins_raw: str = Field(default="", alias="RASTRO_MCP_ALLOWED_ORIGINS")
    mcp_max_result_bytes: int = Field(
        default=262_144, ge=4096, le=16 * 1024 * 1024, alias="RASTRO_MCP_MAX_RESULT_BYTES"
    )
    pat_max_days: int = Field(default=90, ge=7, le=365, alias="RASTRO_PAT_MAX_DAYS")
    agent_rate_per_min: int = Field(default=60, ge=1, le=10_000, alias="RASTRO_AGENT_RATE_PER_MIN")
    agent_write_rate_per_min: int = Field(
        default=20, ge=1, le=10_000, alias="RASTRO_AGENT_WRITE_RATE_PER_MIN"
    )
    # solicitudes pendientes por token (por usuario, 20 fijo: core/agents/limits.py)
    agent_max_pending: int = Field(default=5, ge=1, le=20, alias="RASTRO_AGENT_MAX_PENDING")
    agent_request_ttl_minutes: int = Field(
        default=15, ge=1, le=60, alias="RASTRO_AGENT_REQUEST_TTL_MINUTES"
    )

    @field_validator("trusted_proxies_raw")
    @classmethod
    def _check_trusted_proxies(cls, v: str) -> str:
        try:
            parse_networks(v)
        except ValueError:
            raise ValueError(
                "RASTRO_TRUSTED_PROXIES: lista de redes CIDR separadas por comas"
            ) from None
        return v

    @property
    def trusted_proxies(self) -> tuple[IPNetwork, ...]:
        return parse_networks(self.trusted_proxies_raw)

    @property
    def mcp_allowed_origins(self) -> list[str]:
        return [p.strip() for p in self.mcp_allowed_origins_raw.split(",") if p.strip()]

    @property
    def egress_allow(self) -> list[str]:
        return [p.strip() for p in self.egress_allow_raw.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
