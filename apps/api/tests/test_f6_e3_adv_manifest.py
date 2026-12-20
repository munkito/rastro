"""Adversarial (caja negra) del manifiesto remoto (F6-13): rechazos totales y por transform."""

import json
from typing import Any

import pytest

from tests.conftest import Client
from tests.f6_e3_adv_support import MIB, TOKEN, manifest, new_server, read_manifest, ready, tdef

BASE = "/api/admin/remote-servers"
GOOD = tdef("bueno")


async def server(admin: Client, sid: str) -> dict[str, Any]:
    return next(s for s in (await admin.get(BASE)).json() if s["id"] == sid)  # type: ignore[no-any-return]


# ---------- rechazo total: se conserva el manifiesto anterior ----------


def pad_manifest(size: int) -> bytes:
    raw = json.dumps(manifest(tdef("bueno", description="x")))
    return (raw[:-1] + "," + '"pad":"' + "a" * 8 + '"}').encode().ljust(size, b" ")


WHOLE: list[tuple[str, dict[str, Any]]] = [
    ("protocolo_otro", {"mf": manifest(protocol="rastro-remote/2")}),
    ("protocolo_mayusculas", {"mf": manifest(protocol="RASTRO-REMOTE/1")}),
    ("protocolo_ausente", {"mf": {"server": {}, "transforms": [GOOD]}}),
    ("protocolo_no_str", {"mf": manifest(protocol=1)}),
    ("201_transforms", {"mf": manifest(*[tdef(f"t{i}") for i in range(201)])}),
    ("json_roto", {"raw": b'{"protocol": "rastro-remote/1", "transforms": ['}),
    ("json_vacio", {"raw": b""}),
    ("json_lista", {"raw": b"[]"}),
    ("json_null", {"raw": b"null"}),
    ("html_200", {"raw": b"<html><body>hola</body></html>"}),
    ("utf8_invalido", {"raw": b"\xff\xfe\x00\x01"}),
    ("mas_de_1_mib", {"raw": pad_manifest(MIB + 1)}),
    ("transforms_no_lista", {"mf": manifest(transforms={"a": 1})}),
    ("transforms_ausente", {"mf": {"protocol": "rastro-remote/1", "server": {}}}),
    ("status_500", {"mf": manifest(), "status": 500}),
    ("status_404", {"mf": manifest(), "status": 404}),
    ("status_401", {"mf": manifest(), "status": 401}),
    ("status_204", {"raw": b"", "status": 204}),
]


@pytest.mark.parametrize(("name", "kw"), WHOLE, ids=[n for n, _ in WHOLE])
async def test_rechazo_total_conserva_el_manifiesto_anterior(
    admin: Client, name: str, kw: dict[str, Any]
) -> None:
    sid = await ready(admin, manifest(GOOD))
    before = (await server(admin, sid))["manifest"]
    assert before["transforms"][0]["id"] == "bueno"
    r = await read_manifest(
        admin, sid, kw.get("mf"), status=kw.get("status", 200), raw=kw.get("raw")
    )
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "manifest_rejected" and r.json()["info"]
    assert TOKEN not in r.text
    after = await server(admin, sid)
    assert after["manifest"] == before and after["transforms"] == ["bueno"]
    assert after["manifest_error"]


async def test_manifiesto_de_exactamente_1_mib_se_acepta(admin: Client) -> None:
    sid = await new_server(admin)
    raw = pad_manifest(MIB)
    assert len(raw) == MIB
    r = await read_manifest(admin, sid, raw=raw)
    assert r.status_code == 200, r.text


async def test_200_transforms_se_aceptan(admin: Client) -> None:
    sid = await new_server(admin)
    r = await read_manifest(admin, sid, manifest(*[tdef(f"t{i}") for i in range(200)]))
    assert r.status_code == 200 and len(r.json()["transforms"]) == 200


async def test_un_manifiesto_bueno_despues_de_uno_malo_se_recupera(admin: Client) -> None:
    sid = await ready(admin, manifest(GOOD))
    await read_manifest(admin, sid, manifest(protocol="x"))
    assert (await server(admin, sid))["manifest_error"]
    r = await read_manifest(admin, sid, manifest(tdef("nuevo")))
    assert r.status_code == 200
    s = await server(admin, sid)
    assert s["transforms"] == ["nuevo"] and s["manifest_error"] is None


# ---------- rechazo de un transform (el resto se acepta, con aviso) ----------

ONE: list[tuple[str, dict[str, Any]]] = [
    ("id_mayusculas", {"id": "Saludo"}),
    ("id_con_punto", {"id": "a.b"}),
    ("id_unicode", {"id": "saludó"}),
    ("id_con_guion", {"id": "a-b"}),
    ("id_vacio", {"id": ""}),
    ("id_65", {"id": "a" * 65}),
    ("id_no_str", {"id": 7}),
    ("id_con_barra", {"id": "../manifest"}),
    ("sin_active", {"active": ...}),
    ("sin_personal_data", {"personal_data": ...}),
    ("active_str", {"active": "false"}),
    ("active_int", {"active": 0}),
    ("active_null", {"active": None}),
    ("personal_data_str", {"personal_data": "true"}),
    ("personal_data_int", {"personal_data": 1}),
    ("input_inexistente", {"input": ["rastro.NoExiste"]}),
    ("outputs_inexistente", {"outputs": ["rastro.NoExiste"]}),
    ("input_str", {"input": "rastro.Domain"}),
    ("outputs_vacio_o_mixto", {"outputs": ["rastro.Phrase", "otro.Tipo"]}),
    ("version_no_semver", {"version": "uno"}),
    ("version_parcial", {"version": "1.0"}),
    ("timeout_9999", {"timeout": 9999}),
    ("timeout_61", {"timeout": 61}),
    ("timeout_cero", {"timeout": 0}),
    ("timeout_negativo", {"timeout": -5}),
    ("timeout_str", {"timeout": "30"}),
    ("ajuste_tipo_desconocido", {"settings": {"a": {"type": "datetime", "default": "x"}}}),
    ("ajuste_default_tipo_malo", {"settings": {"n": {"type": "int", "default": "uno"}}}),
    ("ajuste_default_bool_por_int", {"settings": {"n": {"type": "int", "default": True}}}),
    ("ajuste_string_con_numero", {"settings": {"s": {"type": "string", "default": 5}}}),
    (
        "ajuste_admin_only",
        {"settings": {"s": {"type": "string", "default": "x", "admin_only": True}}},
    ),
    ("ajustes_no_dict", {"settings": ["a"]}),
    ("ajuste_sin_tipo", {"settings": {"s": {"default": "x"}}}),
]


@pytest.mark.parametrize(("name", "over"), ONE, ids=[n for n, _ in ONE])
async def test_transform_hostil_se_rechaza_solo_el_y_avisa(
    admin: Client, name: str, over: dict[str, Any]
) -> None:
    bad = tdef("malo")
    for k, v in over.items():
        if v is ...:
            bad.pop(k)
        else:
            bad[k] = v
    sid = await new_server(admin)
    r = await read_manifest(admin, sid, manifest(GOOD, bad))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transforms"] == ["bueno"], body["transforms"]
    assert len(body["warnings"]) == 1
    assert TOKEN not in r.text
    assert (await admin.get("/api/admin/transforms")).json()[
        "transforms"
    ]  # la lista sigue sirviendo


async def test_tipos_de_ajuste_se_normalizan(admin: Client) -> None:
    settings = {
        "a": {"type": "int", "default": 1},
        "b": {"type": "float", "default": 1.5},
        "c": {"type": "bool", "default": False},
        "d": {"type": "integer", "default": 2},
        "e": {"type": "number", "default": 2.5},
        "f": {"type": "boolean", "default": True},
        "g": {"type": "string", "default": "x"},
    }
    sid = await ready(admin, manifest(tdef("t", settings=settings)))
    s = (await server(admin, sid))["manifest"]["transforms"][0]["settings"]
    assert {k: v["type"] for k, v in s.items()} == dict(
        a="integer", b="number", c="boolean", d="integer", e="number", f="boolean", g="string"
    )
    listed = next(
        t
        for t in (await admin.get("/api/admin/transforms")).json()["transforms"]
        if t["id"] == "remote.adv.t"
    )
    assert listed["remote"] is True and listed["server"] == "adv"


async def test_ids_repetidos_se_rechazan_los_repetidos(admin: Client) -> None:
    sid = await new_server(admin)
    r = await read_manifest(admin, sid, manifest(tdef("dup"), tdef("dup"), tdef("otro")))
    assert r.status_code == 200
    assert r.json()["warnings"]
    assert r.json()["transforms"].count("dup") <= 1
    assert "otro" in r.json()["transforms"]


async def test_id_remoto_igual_al_de_un_transform_local_no_lo_suplanta(admin: Client) -> None:
    """Un servidor llamado `core` con un transform cuyo id imita a uno local no pisa el original."""
    local = [t["id"] for t in (await admin.get("/api/admin/transforms")).json()["transforms"]]
    victim = next(t for t in local if t.startswith("core."))
    parts = victim.split(".")
    sid = await new_server(admin, parts[0])
    await read_manifest(admin, sid, manifest(tdef(parts[-1]), tdef("_".join(parts[1:]))))
    after = (await admin.get("/api/admin/transforms")).json()["transforms"]
    ids = [t["id"] for t in after]
    assert len(ids) == len(set(ids)), "ids repetidos en la lista"
    original = next(t for t in after if t["id"] == victim)
    assert original["remote"] is False
    assert all(t["remote"] is True for t in after if t["id"].startswith(f"remote.{parts[0]}."))


async def test_dos_servidores_con_el_mismo_id_de_transform_no_chocan(admin: Client) -> None:
    await ready(admin, manifest(tdef("x")), name="uno")
    sid2 = await new_server(admin, "dos", url="https://remoto.example")
    await read_manifest(admin, sid2, manifest(tdef("x")))
    ids = [t["id"] for t in (await admin.get("/api/admin/transforms")).json()["transforms"]]
    assert "remote.uno.x" in ids and "remote.dos.x" in ids


async def test_texto_hostil_en_manifiesto_se_devuelve_como_dato(admin: Client) -> None:
    evil = "<script>alert(1)</script>" + "‮" + "x" * 50
    sid = await ready(admin, manifest(tdef("t", display_name=evil[:200], description=evil)))
    r = await admin.get(BASE)
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers.get("x-content-type-options", "nosniff").lower() == "nosniff"
    assert (await server(admin, sid))["transforms"] == ["t"]


async def test_lista_publica_oculta_remotos_de_un_servidor_desactivado(admin: Client) -> None:
    sid = await ready(admin, manifest(GOOD))
    ids = lambda r: [t["id"] for t in r.json()]  # noqa: E731
    assert "remote.adv.bueno" in ids(await admin.get("/api/transforms"))
    await admin.patch(f"{BASE}/{sid}", json={"enabled": False})
    assert "remote.adv.bueno" not in ids(await admin.get("/api/transforms"))
    adm = [t["id"] for t in (await admin.get("/api/admin/transforms")).json()["transforms"]]
    assert "remote.adv.bueno" not in adm
