"""Manifiesto `rastro-remote/1`, URL del servidor y `case_id_hash` (F6 · E3, sin BD)."""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from rastro_api.core.transforms.remote_manifest import ManifestError, parse_manifest
from rastro_api.core.transforms.remote_run import RemoteError, case_id_hash, parse_response
from rastro_api.core.transforms.remote_servers import normalize_url
from tests.remote_fixtures import CORREOS, SALUDO, manifest

CATALOG = {"rastro.Domain", "rastro.Phrase", "rastro.EmailAddress", "rastro.IPv4Address"}


@pytest.fixture(autouse=True)
async def clean() -> AsyncIterator[None]:
    """Anula la fixture `clean` de conftest: estas pruebas no usan Postgres ni Redis."""
    yield


def parse(body: Any) -> tuple[dict[str, Any], list[str]]:
    return parse_manifest(json.dumps(body).encode(), CATALOG)


def test_manifiesto_valido_se_normaliza() -> None:
    m, warnings = parse(manifest())
    assert warnings == []
    assert m["protocol"] == "rastro-remote/1"
    saludo, correos = m["transforms"]
    assert saludo["id"] == "dominio_a_saludo" and saludo["timeout"] == 30.0
    assert saludo["settings"] == {"prefijo": {"type": "string", "default": "Hola"}}
    assert correos["display_name"] == "dominio_a_correos" and correos["timeout"] == 30.0
    assert correos["personal_data"] is True and correos["active"] is True


@pytest.mark.parametrize(
    "body",
    [
        manifest(protocol="rastro-remote/2"),
        manifest(protocol=1),
        {"transforms": []},
        manifest(transforms="no"),
        [],
    ],
)
def test_protocolo_o_forma_incorrectos_rechazan_todo(body: Any) -> None:
    with pytest.raises(ManifestError):
        parse(body)


def test_json_roto_y_mas_de_1_mib() -> None:
    with pytest.raises(ManifestError, match="JSON"):
        parse_manifest(b"{no", CATALOG)
    big = json.dumps(manifest(relleno="x" * (1024 * 1024))).encode()
    with pytest.raises(ManifestError, match="1 MiB"):
        parse_manifest(big, CATALOG)


def test_mas_de_200_transforms() -> None:
    many = [{**SALUDO, "id": f"t{i}"} for i in range(201)]
    with pytest.raises(ManifestError, match="200"):
        parse(manifest(*many))
    m, _ = parse(manifest(*many[:200]))
    assert len(m["transforms"]) == 200


@pytest.mark.parametrize(
    ("patch", "drop"),
    [
        ({"id": "Mayúsculas"}, None),
        ({"id": "con.punto"}, None),
        ({"id": "x" * 65}, None),
        ({}, "active"),
        ({}, "personal_data"),
        ({"active": "false"}, None),
        ({"personal_data": 0}, None),
        ({"input": ["rastro.NoExiste"]}, None),
        ({"outputs": ["otro.Tipo"]}, None),
        ({"outputs": []}, None),
        ({}, "input"),
        ({"version": "1.0"}, None),
        ({"timeout": 61}, None),
        ({"timeout": 0}, None),
        ({"timeout": True}, None),
        ({"settings": {"n": {"type": "list"}}}, None),
        ({"settings": {"n": {"type": "int", "default": "dos"}}}, None),
        ({"settings": {"n": {"type": "int", "default": True}}}, None),
        ({"settings": {"n": {"type": "string", "admin_only": True}}}, None),
    ],
)
def test_transform_malo_se_rechaza_solo_el(patch: dict[str, Any], drop: str | None) -> None:
    bad = {**SALUDO, **patch}
    if drop:
        bad.pop(drop)
    m, warnings = parse(manifest(bad, CORREOS))
    assert [t["id"] for t in m["transforms"]] == ["dominio_a_correos"]
    assert len(warnings) == 1 and "rechazado" in warnings[0]


def test_id_repetido_y_entrada_que_no_es_objeto() -> None:
    m, warnings = parse(manifest(SALUDO, SALUDO, "texto"))  # type: ignore[arg-type]
    assert [t["id"] for t in m["transforms"]] == ["dominio_a_saludo"]
    assert len(warnings) == 2 and "repetido" in warnings[0]


def test_tipos_de_ajuste_del_protocolo_se_traducen_a_los_del_sdk() -> None:
    settings = {
        "a": {"type": "int", "default": 2},
        "b": {"type": "float", "default": 0.5},
        "c": {"type": "bool", "default": False},
        "d": {"type": "string"},
        "e": {"type": "integer", "default": 1},
    }
    m, warnings = parse(manifest({**SALUDO, "settings": settings}))
    assert warnings == []
    got = {k: v["type"] for k, v in m["transforms"][0]["settings"].items()}
    assert got == {"a": "integer", "b": "number", "c": "boolean", "d": "string", "e": "integer"}


@pytest.mark.parametrize(
    "url",
    [
        "ftp://remoto.example",
        "https://usuario:clave@remoto.example",
        "https://remoto.example/?a=1",
        "https://remoto.example/#x",
        "remoto.example",
        "https://",
        "https://remoto.example/" + "a" * 2048,
        "https://remoto.example/\n",
    ],
)
def test_url_del_servidor_invalida(url: str) -> None:
    with pytest.raises(ValueError):
        normalize_url(url)


def test_url_valida_sin_barra_final() -> None:
    assert normalize_url("http://10.0.0.5:8090/rastro/") == "http://10.0.0.5:8090/rastro"


def test_case_id_hash_estable_por_caso_y_distinto_del_id() -> None:
    master = b"m" * 32
    a, b = uuid.uuid4(), uuid.uuid4()
    ha = case_id_hash(master, a)
    assert ha == case_id_hash(master, a) == case_id_hash(master, str(a))
    assert ha != case_id_hash(master, b) and len(ha) == 64
    assert str(a) not in ha and a.hex not in ha
    assert ha != case_id_hash(b"n" * 32, a)  # depende de la clave maestra


@pytest.mark.parametrize(
    "body", [b"[]", b"{roto", b'{"entities": "x"}', b"x" * (5 * 1024 * 1024 + 1)]
)
def test_respuesta_de_run_no_valida(body: bytes) -> None:
    with pytest.raises(RemoteError):
        parse_response(body)
