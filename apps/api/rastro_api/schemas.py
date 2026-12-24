"""Esquemas de entrada y salida de la API (docs/api/F0.md)."""

import re
import uuid
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rastro_api.core.auth.passwords import password_problem

GlobalRole = Literal["admin", "analyst", "viewer", "auditor"]
CaseRole = Literal["owner", "editor", "viewer"]
LegalBasis = Literal[
    "consent", "legal_obligation", "public_interest", "legitimate_interest", "internal_security"
]
CaseStatus = Literal["open", "closed", "archived"]
USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
MIN_BALANCING = 50


def _has_nul(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    @model_validator(mode="before")
    @classmethod
    def no_nul_bytes(cls, data: Any) -> Any:
        """PostgreSQL no admite \\x00 en texto: se rechaza con 422 en vez de un 500."""
        if _has_nul(data):
            raise ValueError("El texto contiene caracteres no válidos")
        return data


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    username: str
    role: GlobalRole
    mfa_enabled: bool
    locale: str
    disabled: bool
    created_at: datetime


class UserRef(BaseModel):
    id: uuid.UUID
    username: str


class LoginIn(Strict):
    username: str = Field(max_length=256)
    password: str = Field(max_length=4096)
    totp: str | None = Field(default=None, max_length=16)


class PasswordIn(Strict):
    password: str = Field(max_length=4096)


class TotpIn(Strict):
    totp: str = Field(max_length=16)


class PasswordChangeIn(Strict):
    current_password: str = Field(max_length=4096)
    new_password: str

    @field_validator("new_password")
    @classmethod
    def strong(cls, v: str) -> str:
        problem = password_problem(v)
        if problem:
            raise ValueError(problem)
        return v


class UserCreateIn(Strict):
    username: str
    password: str
    role: GlobalRole
    locale: Literal["es", "en"] = "es"

    @field_validator("username")
    @classmethod
    def valid_username(cls, v: str) -> str:
        if not USERNAME_RE.fullmatch(v):
            raise ValueError("Usuario: 3-32 caracteres en minúscula, dígitos, '.', '_' o '-'")
        return v

    @field_validator("password")
    @classmethod
    def strong(cls, v: str) -> str:
        problem = password_problem(v)
        if problem:
            raise ValueError(problem)
        return v


class UserPatchIn(Strict):
    role: GlobalRole | None = None
    disabled: bool | None = None


def utc_today() -> date:
    """Fecha de hoy en UTC: la misma que usa la base jurídica (`legal_basis_ok`), sea cual sea la
    zona horaria del contenedor."""
    return datetime.now(UTC).date()


class CaseFields(Strict):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)
    purpose: str = Field(min_length=10, max_length=2000)
    legal_basis: LegalBasis
    balancing_text: str | None = Field(default=None, max_length=10_000)
    review_date: date | None = None
    retention_until: date
    status: CaseStatus = "open"
    tags: list[str] = Field(default_factory=list, max_length=20)
    agent_access: bool = False  # F7 (Q2): apagado por defecto; cambiarlo es solo del dueño

    @field_validator("name")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("No puede estar vacío")
        return v

    @field_validator("purpose")
    @classmethod
    def meaningful_purpose(cls, v: str) -> str:
        if len(v.strip()) < 10:
            raise ValueError("La finalidad necesita al menos 10 caracteres con contenido")
        return v

    @field_validator("tags")
    @classmethod
    def tag_limits(cls, v: list[str]) -> list[str]:
        for tag in v:
            if not tag.strip() or len(tag) > 50:
                raise ValueError("Cada etiqueta debe tener entre 1 y 50 caracteres")
        return v

    @model_validator(mode="after")
    def legal_rules(self) -> "CaseFields":
        if self.retention_until <= utc_today():
            raise ValueError("retention_until debe ser posterior a hoy")
        if self.legal_basis == "legitimate_interest":
            text = (self.balancing_text or "").strip()
            if len(text) < MIN_BALANCING:
                raise ValueError(
                    f"Con interés legítimo, balancing_text necesita {MIN_BALANCING} caracteres"
                )
        return self


class CaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    description: str
    purpose: str
    legal_basis: LegalBasis
    balancing_text: str | None
    review_date: date | None
    retention_until: date
    status: CaseStatus
    tags: list[str]
    agent_access: bool = False
    created_by: uuid.UUID
    created_at: datetime
    purged_at: datetime | None = None  # F8-03: la retención lo purgó
    my_role: CaseRole | None = None


class MemberIn(Strict):
    role: CaseRole


class MemberOut(BaseModel):
    user_id: uuid.UUID
    username: str
    role: CaseRole


class GraphIn(Strict):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("No puede estar vacío")
        return v.strip()


class GraphOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    case_id: uuid.UUID
    name: str
    version: int
    created_at: datetime


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    at: datetime
    actor: str
    actor_kind: str
    action: str
    case_id: uuid.UUID | None
    target: str | None
    details: dict[str, Any]
