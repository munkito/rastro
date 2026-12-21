"""Adversariales a ciegas de las definiciones de machines (F5-02 a F5-06; docs/api/F5.md §1):
permisos, YAML malformado, topes y expresiones. Nada puede dar 500."""

import asyncio

import pytest

from rastro_api.core.transforms.registry import TransformRegistry
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_runs_support import HEAD, ONE, codes, mk, validate, yml

pytest_plugins = ["tests.machine_run_fixtures"]

PKG = "core.domain_footprint"
DUP = (
    HEAD.replace("display_name: Adv\n", "display_name: a\ndisplay_name: b\n")
    + "  - run: demo.x.dns_to_ip\n"
)


@pytest.fixture(autouse=True)
def _demo(reg: TransformRegistry) -> None:
    """Todas las pruebas de este fichero ven los transforms `demo`."""


async def _custom(client: Client, yaml: str = ONE) -> str:
    r = await mk(client, yaml)
    assert r.status_code == 201, r.text[:300]
    ref: str = r.json()["ref"]
    return ref


# --- permisos ----------------------------------------------------------------------------------


@pytest.mark.parametrize("role", ["viewer", "auditor"])
async def test_lectores_no_escriben_pero_leen_y_validan(
    admin: Client, make_user: MakeClient, role: str
) -> None:
    ref = await _custom(admin)
    c = await make_user("lector", role)
    assert (await c.get("/api/machines")).status_code == 200
    assert (await c.get(f"/api/machines/{ref}")).status_code == 200
    assert (await validate(c, ONE))["valid"] is True
    assert (await mk(c, ONE)).status_code == 403
    v = (await admin.get(f"/api/machines/{ref}")).json()["version"]
    assert (
        await c.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": v})
    ).status_code == 403
    assert (await c.delete(f"/api/machines/{ref}")).status_code == 403
    assert (await c.post(f"/api/machines/{ref}/duplicate")).status_code == 403
    assert (await c.post(f"/api/machines/{PKG}/duplicate")).status_code == 403
    assert (await admin.get(f"/api/machines/{ref}")).status_code == 200


async def test_sin_sesion_o_sin_csrf(anon: Client, admin: Client) -> None:
    ref = await _custom(admin)
    assert (await anon.get("/api/machines")).status_code == 401
    assert (await anon.post("/api/machines/validate", json={"yaml": ONE})).status_code == 401
    admin.headers.pop("X-Rastro-CSRF")
    r = await admin.post("/api/machines", json={"yaml": ONE})
    assert r.status_code in (400, 403)
    assert (await admin.delete(f"/api/machines/{ref}")).status_code in (400, 403)


async def test_un_analista_no_toca_la_de_otro_pero_un_admin_si(
    admin: Client, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana, bob = await make_user("ana"), await make_user("bob")
    ref = await _custom(ana)
    v = (await bob.get(f"/api/machines/{ref}")).json()
    assert v["editable"] is False
    assert (
        await bob.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": 1})
    ).status_code == 403
    assert (await bob.delete(f"/api/machines/{ref}")).status_code == 403
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": 1})
    assert r.status_code == 200 and r.json()["version"] == 2
    dup = await bob.post(f"/api/machines/{ref}/duplicate")  # copiar la de otra es válido
    assert dup.status_code == 201 and dup.json()["created_by"]["username"] == "bob"
    assert dup.json()["ref"] != ref and "id:" not in dup.json()["yaml"]
    assert (await admin.delete(f"/api/machines/{ref}")).status_code == 204
    actions = {e["action"] for e in await audit_log()}
    assert {
        "machine.created",
        "machine.updated",
        "machine.deleted",
        "machine.duplicated",
    } <= actions


async def test_las_de_paquete_son_de_solo_lectura(
    admin: Client, make_user: MakeClient, audit_log: AuditReader
) -> None:
    ana = await make_user("ana")
    for c in (ana, admin):
        r = await c.put(f"/api/machines/{PKG}", json={"yaml": ONE, "version": 1})
        assert (r.status_code, r.json()["detail"]) == (409, "machine_readonly")
        r = await c.delete(f"/api/machines/{PKG}")
        assert (r.status_code, r.json()["detail"]) == (409, "machine_readonly")
    dup = await ana.post(f"/api/machines/{PKG}/duplicate")
    assert dup.status_code == 201 and dup.json()["ref"].startswith("custom.")
    assert dup.json()["editable"] is True and dup.json()["source"] == "custom"
    [e] = await audit_log(action="machine.duplicated")
    assert e["details"]["from"] == PKG


@pytest.mark.parametrize(
    "ref",
    ["custom.no-es-uuid", "custom.", "custom", "../../etc/passwd", "x" * 5000, "custom.%00",
     "core.domain_footprint%2F..", "\u0421USTOM.1", "custom." + "0" * 36,
     "'; DROP TABLE machines;--"],
)  # fmt: skip
async def test_refs_raros_dan_404_nunca_500(admin: Client, ref: str) -> None:
    assert (await admin.get(f"/api/machines/{ref}")).status_code == 404
    assert (await admin.delete(f"/api/machines/{ref}")).status_code in (404, 409)
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": 1})
    assert r.status_code in (404, 409)
    assert (await admin.post(f"/api/machines/{ref}/duplicate")).status_code == 404


# --- versión y cuota ---------------------------------------------------------------------------


async def test_version_obsoleta_y_ediciones_simultaneas(admin: Client) -> None:
    ref = await _custom(admin)
    ok = await admin.put(
        f"/api/machines/{ref}", json={"yaml": ONE + "  - bookmark: red\n", "version": 1}
    )
    assert ok.status_code == 200 and ok.json()["version"] == 2
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": 1})
    assert (r.status_code, r.json()["detail"], r.json()["version"]) == (409, "version_conflict", 2)
    rs = await asyncio.gather(
        *[
            admin.put(
                f"/api/machines/{ref}", json={"yaml": ONE + f"  - wait: {i + 1}\n", "version": 2}
            )
            for i in range(6)
        ]
    )
    assert sorted(r.status_code for r in rs) == [200] + [409] * 5
    assert (await admin.get(f"/api/machines/{ref}")).json()["version"] == 3


@pytest.mark.parametrize("version", [0, -1, 2**63, "abc", None, 1.5, [1]])
async def test_version_absurda_no_es_500(admin: Client, version: object) -> None:
    ref = await _custom(admin)
    r = await admin.put(f"/api/machines/{ref}", json={"yaml": ONE, "version": version})
    assert r.status_code in (409, 422), r.text[:200]


async def test_tope_de_200_y_carrera_en_el_limite(admin: Client, make_user: MakeClient) -> None:
    ana, bob = await make_user("ana"), await make_user("bob")
    refs = [await _custom(ana) for _ in range(196)]
    rs = await asyncio.gather(*[mk(ana, ONE) for _ in range(8)])
    total = 196 + sum(r.status_code == 201 for r in rs)
    assert total <= 200, f"{total} machines propias (tope 200)"
    assert (await mk(ana, ONE)).status_code == 409 or total < 200
    while (await mk(ana, ONE)).status_code == 201:
        total += 1
    r = await mk(ana, ONE)
    assert (r.status_code, r.json()["detail"]) == (409, "quota_exceeded")
    dup = await ana.post(f"/api/machines/{refs[0]}/duplicate")
    assert (dup.status_code, dup.json()["detail"]) == (409, "quota_exceeded")
    assert (await mk(bob, ONE)).status_code == 201  # el tope es por usuario
    assert (await ana.delete(f"/api/machines/{refs[0]}")).status_code == 204
    assert (await mk(ana, ONE)).status_code == 201


# --- YAML malformado ---------------------------------------------------------------------------


def _pad(n: int) -> str:
    base = ONE
    return base + "#" * (n - len(base.encode()) - 1) + "\n"


async def test_tope_de_64_kib_exacto(admin: Client) -> None:
    exact = _pad(64 * 1024)
    assert len(exact.encode()) == 64 * 1024
    assert (await mk(admin, exact)).status_code == 201
    over = _pad(64 * 1024 + 1)
    r = await mk(admin, over)
    assert (r.status_code, r.json()["detail"]) == (422, "machine_invalid")
    assert "too_large" in {p["code"] for p in r.json()["problems"]}
    assert len(r.text) < 5000  # no devuelve el YAML recibido
    assert "too_large" in codes(await validate(admin, over))


async def test_yaml_gigante_en_el_cuerpo_se_rechaza_sin_500(admin: Client) -> None:
    r = await admin.post("/api/machines/validate", json={"yaml": "a: 1\n" * 2_000_000})
    assert r.status_code in (200, 413, 422)
    if r.status_code == 200:
        assert r.json()["valid"] is False and len(r.text) < 20_000


BOMB = (
    "a: &a [x, x, x, x, x, x, x, x, x]\nb: &b [*a, *a, *a, *a, *a, *a, *a, *a, *a]\n"
    "c: &c [*b, *b, *b, *b, *b, *b, *b, *b, *b]\nd: &d [*c, *c, *c, *c, *c, *c, *c, *c, *c]\n"
    "e: &e [*d, *d, *d, *d, *d, *d, *d, *d, *d]\nf: &f [*e, *e, *e, *e, *e, *e, *e, *e, *e]\n"
    "g: &g [*f, *f, *f, *f, *f, *f, *f, *f, *f]\nh: &h [*g, *g, *g, *g, *g, *g, *g, *g, *g]\n"
    "i: &i [*h, *h, *h, *h, *h, *h, *h, *h, *h]\n" + ONE
)


@pytest.mark.parametrize(
    "yaml",
    [
        BOMB,
        ONE + "x: &a 1\ny: *a\n",
        ONE + "x: !!python/object/apply:os.system ['id']\n",
        ONE + "x: !!binary aGk=\n",
        ONE.replace("display_name: Adv", "display_name: &n Adv") + "z: *n\n",
        "<<: {display_name: x}\n" + ONE,
        DUP,
        ONE + "1: dos\n",
        ONE + "? [a, b]\n: c\n",
        "",
        "---\n---\n" + ONE,
        "- no\n- es\n- un\n- mapa\n",
        "\x00" + ONE,
        ONE + "﻿",
        "display_name: [\n",
        "{" * 3000,
        "a: " + "[" * 100 + "]" * 100 + "\n",
        ONE.replace("steps:", "steps: null"),
        ONE.replace("steps:", "steps: {a: 1}"),
        ONE.replace("input: rastro.DNSName", "input: [rastro.DNSName, 7]"),
        ONE.replace("input: rastro.DNSName", "input: 0x10"),
        ONE.replace("Adv", "Ad‮v"),
    ],
    ids=lambda y: (y[:18] + str(len(y))).replace("\n", "|"),
)
async def test_yaml_hostil_no_valida_y_no_da_500(admin: Client, yaml: str) -> None:
    body = await validate(admin, yaml)
    r = await mk(admin, yaml)
    if body["valid"]:
        assert r.status_code == 201
    else:
        assert (r.status_code, r.json()["detail"]) == (422, "machine_invalid"), r.text[:200]
        assert len(r.text) < 20_000


@pytest.mark.parametrize(
    "yaml,code",
    [
        (BOMB, "alias"),
        (ONE + "x: &a 1\ny: *a\n", "alias"),
        (DUP, "duplicate_key"),
    ],
)  # fmt: skip
async def test_codigos_documentados_del_cargador(admin: Client, yaml: str, code: str) -> None:
    body = await validate(admin, yaml)
    assert body["valid"] is False and body["problems"]
    if code != "alias":  # el código del alias no está en la API; solo que no valide
        assert code in codes(body)


async def test_anidamiento_de_64(admin: Client) -> None:
    deep = ONE + "x: " + "[" * 65 + "]" * 65 + "\n"
    assert (await validate(admin, deep))["valid"] is False
    assert (await mk(admin, deep)).status_code == 422
    ok = ONE + "x: " + "[" * 5 + "]" * 5 + "\n"
    r = await validate(admin, ok)  # una clave desconocida puede no valer, pero no es un 500
    assert isinstance(r["valid"], bool)


@pytest.mark.parametrize("raw", [None, 5, ["a"], {"a": 1}, True])
async def test_cuerpo_con_yaml_que_no_es_texto(admin: Client, raw: object) -> None:
    for path in ("/api/machines", "/api/machines/validate"):
        r = await admin.post(path, json={"yaml": raw})
        assert r.status_code == 422, (path, r.text[:200])
        assert "ejemplo" not in r.text
    assert (await admin.post("/api/machines", json={})).status_code == 422
    assert (await admin.post("/api/machines", content=b"{no json")).status_code == 422


@pytest.mark.parametrize(
    "line,expect",
    [
        ("id: core.domain_footprint\n", "id_namespace"),
        ("id: core.evil\n", "id_namespace"),
        ("id: \u0441ustom.abc\n", "id_namespace"),  # c cirílica
        ("id: custom​.abc\n", "id_namespace"),
        ("id: CUSTOM.abc\n", "id_namespace"),
        ("id: ../custom.abc\n", "id_namespace"),
    ],
)
async def test_id_de_una_machine_propia_solo_con_custom(
    admin: Client, line: str, expect: str
) -> None:
    yaml = line + ONE
    body = await validate(admin, yaml)
    assert body["valid"] is False and expect in codes(body)
    assert (await mk(admin, yaml)).status_code == 422


async def test_id_custom_se_ignora_y_el_ref_lo_pone_el_servidor(admin: Client) -> None:
    r = await mk(admin, "id: custom.elegido\n" + ONE)
    assert r.status_code == 201
    assert r.json()["ref"] != "custom.elegido" and r.json()["ref"].startswith("custom.")
    assert (await admin.get("/api/machines/custom.elegido")).status_code == 404


async def test_guardar_dos_veces_el_mismo_yaml_da_dos_machines(admin: Client) -> None:
    a, b = await _custom(admin), await _custom(admin)
    assert a != b


# --- topes de la definición --------------------------------------------------------------------


def _many(n: int) -> str:
    return yml(*(["bookmark: red"] * n))


async def test_cincuenta_pasos_si_cincuenta_y_uno_no(admin: Client) -> None:
    ok = await validate(admin, _many(50))
    assert ok["valid"] is True, ok["problems"]
    over = await validate(admin, _many(51))
    assert over["valid"] is False and "too_many_steps" in codes(over)
    # las ramas de parallel cuentan: 1 + 8 ramas por 7 paralelos = 57
    par = "parallel: [" + ", ".join(["{run: demo.x.dns_to_ip}"] * 8) + "]"
    first = "run: demo.x.dns_to_ip"
    assert (await validate(admin, yml(first, *[par] * 6)))[
        "valid"
    ] is True  # 1 + 48 + ... = 49 o 50
    r = await validate(admin, yml(first, *[par] * 7))
    assert r["valid"] is False


async def test_parallel_ramas_y_anidamiento(admin: Client) -> None:
    run = "{run: demo.x.dns_to_ip}"
    nueve = "parallel: [" + ", ".join([run] * 9) + "]"
    assert (await validate(admin, yml(nueve)))["valid"] is False
    ocho = "parallel: [" + ", ".join([run] * 8) + "]"
    assert (await validate(admin, yml(ocho)))["valid"] is True
    anidado = "parallel: [{parallel: [" + run + "]}, " + run + "]"
    assert (await validate(admin, yml(anidado)))["valid"] is False
    vacio = "parallel: []"
    assert (await validate(admin, yml(vacio)))["valid"] is False


@pytest.mark.parametrize(
    "steps,valid",
    [
        (["run: demo.x.dns_to_ip", "wait: 300"], True),
        (["run: demo.x.dns_to_ip", "wait: 301"], False),
        (["run: demo.x.dns_to_ip", "wait: 0"], None),
        (["run: demo.x.dns_to_ip", "wait: -5"], False),
        (["run: demo.x.dns_to_ip", "wait: 1.5"], None),
        (["run: demo.x.dns_to_ip", "wait: 1e9"], False),
        (["run: demo.x.dns_to_ip", "wait: nan"], False),
        (["run: demo.x.dns_to_ip", "wait: .inf"], False),
        (["run: demo.x.dns_to_ip"] + ["wait: 300"] * 6, True),  # 1.800 s en total
        (["run: demo.x.dns_to_ip"] + ["wait: 300"] * 6 + ["wait: 1"], False),
        (["run: demo.x.dns_to_ip"] + ["wait: 200"] * 10, False),
    ],
)
async def test_topes_de_wait(admin: Client, steps: list[str], valid: bool | None) -> None:
    body = await validate(admin, yml(*steps))
    if valid is not None:
        assert body["valid"] is valid, body["problems"]


@pytest.mark.parametrize(
    "secs,valid",
    [(59, False), (60, True), (3600, True), (86400, True), (86401, False), (0, False), (-1, False)],
)
async def test_topes_de_prompt_timeout(admin: Client, secs: int, valid: bool) -> None:
    y = yml("run: demo.x.dns_to_ip", f"prompt_user: {{text: hola, timeout: {secs}}}")
    assert (await validate(admin, y))["valid"] is valid


async def test_prompt_texto_largo_y_vacio(admin: Client) -> None:
    for text, valid in (("a" * 500, True), ("a" * 501, False), ("", None)):
        y = yml("run: demo.x.dns_to_ip", f"prompt_user: {{text: '{text}'}}")
        body = await validate(admin, y)
        if valid is not None:
            assert body["valid"] is valid


@pytest.mark.parametrize(
    "n,valid", [(5000, True), (10000, True), (10001, False), (0, False), (-5, False)]
)
async def test_max_entities(admin: Client, n: int, valid: bool) -> None:
    y = yml("run: demo.x.dns_to_ip", extra=f"max_entities: {n}\n")
    assert (await validate(admin, y))["valid"] is valid


@pytest.mark.parametrize(
    "limit,valid",
    [
        (12, True),
        (50, True),
        (256, True),
        (1000, True),
        (10000, True),
        (13, False),
        (0, False),
        (-12, False),
        (99999, False),
    ],
)
async def test_limit_del_run(admin: Client, limit: int, valid: bool) -> None:
    y = yml(f"{{run: demo.x.dns_to_ip, limit: {limit}}}")
    assert (await validate(admin, y))["valid"] is valid


async def test_referencias_y_settings(admin: Client) -> None:
    b = await validate(admin, yml("run: demo.x.no_existe"))
    assert "unknown_transform" in codes(b) and b["valid"] is False
    b = await validate(admin, yml("run: ../../etc/passwd"))
    assert b["valid"] is False
    b = await validate(admin, yml("run: demo.x.personal"))  # primer paso de otro tipo de entrada
    assert "not_applicable" in codes(b)
    b = await validate(admin, yml("{run: demo.x.dns_to_ip, settings: {inventado: 1}}"))
    assert b["valid"] is False
    b = await validate(admin, yml("{run: demo.x.dns_to_ip, settings: {n: 3}}"))
    assert b["valid"] is True


async def test_transform_deshabilitado_guarda_pero_no_disponible(admin: Client) -> None:
    assert (
        await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json={"enabled": False})
    ).status_code == 200
    body = await validate(admin, ONE)
    assert body["valid"] is True and body["available"] is False
    assert "disabled_transform" in codes(body)
    r = await mk(admin, ONE)
    assert r.status_code == 201 and r.json()["available"] is False
    assert r.json()["unavailable"] == [
        {"transform": "demo.x.dns_to_ip", "code": "disabled_transform"}
    ]


async def test_el_error_no_repite_la_entrada_sin_limite(admin: Client) -> None:
    long = "x" * 4000
    for y in (yml(f"run: demo.{long}"), yml(f"bookmark: {long}"), yml(f"filter: {{type: {long}}}")):
        r = await mk(admin, y)
        assert r.status_code == 422
        assert len(r.text) < 3000, len(r.text)  # F5-03: y la API no devuelve lo enviado
        assert len((await admin.post("/api/machines/validate", json={"yaml": y})).text) < 3000


async def test_validar_no_guarda_ni_audita(admin: Client, audit_log: AuditReader) -> None:
    for _ in range(3):
        await validate(admin, ONE)
        await validate(admin, "{{{")
    assert (await admin.get("/api/machines")).json() == [] or all(
        m["source"] == "package" for m in (await admin.get("/api/machines")).json()
    )
    assert [e for e in await audit_log() if e["action"].startswith("machine.")] == []


async def test_listado_pagina_y_rechaza_limites(admin: Client) -> None:
    assert (await admin.get("/api/machines?limit=0")).status_code == 422
    assert (await admin.get("/api/machines?limit=501")).status_code == 422
    assert (await admin.get("/api/machines?limit=-1")).status_code == 422
    assert (await admin.get("/api/machines?offset=-1")).status_code == 422
    assert (await admin.get("/api/machines?limit=abc")).status_code == 422
    assert (await admin.get("/api/machines?limit=1&offset=100000")).json() == []
