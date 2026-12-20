"""Contrato del decorador @transform y del contexto de pruebas (F2-01, F2-02)."""

import hashlib

import pytest

from rastro_sdk import OutEntity, TransformSpecError, spec_of, transform
from rastro_sdk.results import InEntity
from rastro_sdk.testing import FakeContext

FULL = dict(
    id="demo.dns.domain_to_ipv4",
    display_name="A IP (DNS A)",
    input="rastro.Domain",
    outputs=["rastro.IPv4Address"],
    description="Resuelve registros A",
    source="DNS público",
    settings={"resolver": {"type": "string", "default": "1.1.1.1"}},
    requires_api_key=None,
    disclaimer=None,
    rate_limit="20/s",
    personal_data=False,
    active=False,
    version="1.0.0",
)


def test_decorador_completo_registra_la_especificacion() -> None:
    @transform(**FULL)
    async def fn(entity: InEntity, ctx: FakeContext) -> list[OutEntity]:
        return [ctx.entity("rastro.IPv4Address", "192.0.2.1", link_label="A")]

    spec = spec_of(fn)
    assert spec.id == "demo.dns.domain_to_ipv4"
    assert spec.inputs == ("rastro.Domain",)
    assert spec.outputs == ("rastro.IPv4Address",)
    assert spec.settings_defaults() == {"resolver": "1.1.1.1"}
    assert spec.rate_limit == "20/s"
    assert spec.timeout == 30.0
    assert spec.cache_ttl == 86400
    assert spec.transform_set == "demo.dns"
    assert spec.active is False
    assert spec.func is fn


@pytest.mark.parametrize("missing", ["id", "input", "version", "active"])
def test_sin_campo_obligatorio_falla_con_su_nombre(missing: str) -> None:
    kw = {k: v for k, v in FULL.items() if k != missing}
    with pytest.raises(TransformSpecError, match=missing):
        transform(**kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("id", "sin_puntos"),
        ("id", "Demo.dns.X"),
        ("version", "1.0"),
        ("rate_limit", "20/d"),
        ("rate_limit", "0/s"),
        ("settings", {"x": {"type": "fecha"}}),
        ("settings", {"x": {"type": "integer", "default": "tres"}}),
        ("settings", {"x": {"type": "string", "admin_only": "si"}}),
        ("input", ""),
        ("outputs", []),
        ("timeout", 0),
        ("cache_ttl", -1),
        ("active", "sí"),
        ("active", 1),
    ],
)
def test_valores_invalidos_se_rechazan(field: str, value: object) -> None:
    with pytest.raises(TransformSpecError, match=field):
        transform(**{**FULL, field: value})  # type: ignore[arg-type]


def test_varias_entradas_y_set_propio() -> None:
    spec = spec_of(
        transform(**{**FULL, "input": ["rastro.Domain", "rastro.DNSName"], "transform_set": "DNS"})(
            _noop_factory()
        )
    )
    assert spec.inputs == ("rastro.Domain", "rastro.DNSName")
    assert spec.transform_set == "DNS"


def test_funcion_no_asincrona_se_rechaza() -> None:
    def sync(entity: InEntity, ctx: FakeContext) -> list[OutEntity]:
        return []

    with pytest.raises(TransformSpecError, match="async"):
        transform(**FULL)(sync)  # type: ignore[arg-type]


def test_spec_of_en_funcion_sin_decorar() -> None:
    async def plain(entity: InEntity, ctx: FakeContext) -> list[OutEntity]:
        return []

    with pytest.raises(TransformSpecError):
        spec_of(plain)


async def test_contexto_de_pruebas_registra_log_progreso_y_hash() -> None:
    ctx = FakeContext(settings={"resolver": "9.9.9.9"}, limit=12)
    ctx.log("info", "consultando")
    ctx.progress(1, 2)
    digest = ctx.raw(b'{"ok":1}', "https://rdap.example/x")
    assert digest == hashlib.sha256(b'{"ok":1}').hexdigest()
    assert ctx.logs == [("info", "consultando")]
    assert ctx.progresses == [(1, 2)]
    assert ctx.raws == [(digest, "https://rdap.example/x")]
    assert ctx.cancelled() is False
    ctx.cancel()
    assert ctx.cancelled() is True


def test_entity_construye_salida_con_enlace() -> None:
    ctx = FakeContext()
    out = ctx.entity("rastro.AS", "AS64496", link_label="origen", properties={"name": "X"})
    assert out == OutEntity(
        type_id="rastro.AS", value="AS64496", properties={"name": "X"}, link_label="origen"
    )


def _noop_factory():  # type: ignore[no-untyped-def]
    async def noop(entity: InEntity, ctx: FakeContext) -> list[OutEntity]:
        return []

    return noop


def test_clave_opcional() -> None:
    @transform(**{**FULL, "optional_api_key": "nvd"})
    async def fn(entity: InEntity, ctx: FakeContext) -> list[OutEntity]:
        return []

    spec = spec_of(fn)
    assert spec.optional_api_key == "nvd" and spec.requires_api_key is None


@pytest.mark.parametrize(
    "bad",
    [
        {"optional_api_key": ""},
        {"optional_api_key": 3},
        {"optional_api_key": "nvd", "requires_api_key": "nvd"},
    ],
)
def test_clave_opcional_invalida(bad: dict[str, object]) -> None:
    with pytest.raises(TransformSpecError, match="api_key"):
        transform(**{**FULL, **bad})  # type: ignore[arg-type]
