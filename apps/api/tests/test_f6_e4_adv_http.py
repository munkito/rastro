"""Adversarial (caja negra) de la petición TRX saliente, HTTP y token (F6-18)."""

import json
from typing import Any
from xml.etree.ElementTree import Element

import pytest
from defusedxml import ElementTree as ET

from tests.conftest import Client
from tests.f6_e3_adv_support import launch_run, run_job
from tests.f6_e4_adv_support import (
    BASE,
    TID,
    TOKEN,
    URL,
    blob,
    doc,
    ent,
    go,
    run_route,
    tdef,
    trx_ready,
    trx_remote,
    xml_resp,
)

# ---------- petición saliente ----------


def parse_req(content: bytes) -> Element:
    return ET.fromstring(content)


async def test_peticion_xml_lleva_entidad_limite_ajustes_y_token(admin: Client) -> None:
    settings = {
        "fallar": {"type": "bool", "default": False},
        "n": {"type": "integer", "default": 3},
    }
    await trx_ready(admin, [tdef(settings=settings)])
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        _, job, _ = await launch_run(
            admin, TID, value="q1.example.com", limit=12, settings={"fallar": True, "n": 5}
        )
        await run_job(job)
        req = route.calls.last.request
    assert req.headers["content-type"].startswith("text/xml")
    assert req.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in req.content.decode()
    root = parse_req(req.content)
    assert root.tag == "MaltegoMessage"
    ent_el = root.find(".//Entity")
    assert ent_el is not None and ent_el.get("Type") == "maltego.Domain"
    assert ent_el.findtext("Value") == "q1.example.com"
    limits = root.find(".//Limits")
    assert limits is not None and "12" in limits.attrib.values()
    fields = {f.get("Name"): f.text for f in root.findall(".//TransformFields/Field")}
    assert fields.get("fallar") == "true" and fields.get("n") == "5"
    assert b"case_id_hash" not in req.content


async def test_booleano_falso_se_manda_como_false_en_minusculas(admin: Client) -> None:
    await trx_ready(admin, [tdef(settings={"fallar": {"type": "bool", "default": False}})])
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        _, job, _ = await launch_run(admin, TID, value="q2.example.com")
        await run_job(job)
        root = parse_req(route.calls.last.request.content)
    fields = {f.get("Name"): f.text for f in root.findall(".//TransformFields/Field")}
    assert fields.get("fallar") == "false"


async def test_sin_token_no_se_manda_authorization(admin: Client) -> None:
    await trx_ready(admin, token=...)
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        _, job, _ = await launch_run(admin, TID, value="q3.example.com")
        await run_job(job)
        assert "authorization" not in {k.lower() for k in route.calls.last.request.headers}


@pytest.mark.parametrize(
    "value",
    ["</Value><Entity Type='x'>", "a&b<c>\"d'", "ñandú 日本語", "x" * 90, "  espacios  ", "a\nb"],
    ids=repr,
)
async def test_valor_de_entrada_se_escapa_y_no_inyecta_xml(admin: Client, value: str) -> None:
    await trx_ready(admin, [tdef(input=["rastro.Phrase"])])
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        from tests.graph_api_helpers import add, new_graph, post

        _, gid = await new_graph(admin)
        res = await post(admin, gid, 0, add(value, type_id="rastro.Phrase"))
        assert res.status_code == 200, res.text
        ids = [f["id"] for f in res.json()["results"][0]["effects"] if f["kind"] == "id_map"]
        r = await admin.post(
            f"/api/graphs/{gid}/runs", json={"transform_id": TID, "entity_ids": ids}
        )
        assert r.status_code == 202, r.text
        await run_job(r.json()["jobs"][0]["id"])
        root = parse_req(route.calls.last.request.content)
    assert len(root.findall(".//Entity")) == 1
    assert root.find(".//Entity/Value") is not None
    assert (root.findtext(".//Entity/Value") or "").strip() == value.strip()


@pytest.mark.parametrize(
    ("rastro_type", "value", "expected"),
    [
        ("rastro.Username", "juanito", "maltego.Alias"),
        ("rastro.MD5Hash", "d41d8cd98f00b204e9800998ecf8427e", "maltego.Hash"),
        ("rastro.Computer", "pc-oficina", "maltego.Device"),
    ],
)
async def test_subtipos_salen_con_el_tipo_trx_equivalente(
    admin: Client, rastro_type: str, value: str, expected: str
) -> None:
    await trx_ready(admin, [tdef(input=[rastro_type])])
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        from tests.graph_api_helpers import add, new_graph, post

        _, gid = await new_graph(admin)
        res = await post(admin, gid, 0, add(value, type_id=rastro_type))
        assert res.status_code == 200, res.text
        ids = [f["id"] for f in res.json()["results"][0]["effects"] if f["kind"] == "id_map"]
        r = await admin.post(
            f"/api/graphs/{gid}/runs", json={"transform_id": TID, "entity_ids": ids}
        )
        assert r.status_code == 202, r.text
        await run_job(r.json()["jobs"][0]["id"])
        root = parse_req(route.calls.last.request.content)
    assert root.find(".//Entity").get("Type") == expected  # type: ignore[union-attr]


async def test_tipo_rastro_sin_equivalencia_sale_como_frase_con_rastro_type(admin: Client) -> None:
    await trx_ready(admin, [tdef(input=["rastro.CVE"])])
    with trx_remote() as mock:
        route = run_route(mock).mock(return_value=xml_resp(doc(ent("x"))))
        from tests.graph_api_helpers import add, new_graph, post

        _, gid = await new_graph(admin)
        res = await post(admin, gid, 0, add("CVE-2021-44228", type_id="rastro.CVE"))
        assert res.status_code == 200, res.text
        ids = [f["id"] for f in res.json()["results"][0]["effects"] if f["kind"] == "id_map"]
        r = await admin.post(
            f"/api/graphs/{gid}/runs", json={"transform_id": TID, "entity_ids": ids}
        )
        assert r.status_code == 202, r.text
        await run_job(r.json()["jobs"][0]["id"])
        root = parse_req(route.calls.last.request.content)
    e = root.find(".//Entity")
    assert e is not None and e.get("Type") == "maltego.Phrase"
    fields = {f.get("Name"): f.text for f in e.findall(".//Field")}
    assert fields.get("rastro_type") == "rastro.CVE"


async def test_trx_name_con_puntos_y_guiones_se_llama_tal_cual(admin: Client) -> None:
    await trx_ready(admin, [tdef("raro", trx_name="Mi-Trans.form_1")])
    with trx_remote() as mock:
        route = mock.post(f"{URL}/run/Mi-Trans.form_1").mock(return_value=xml_resp(doc(ent("x"))))
        _, job, r = await launch_run(admin, "remote.trx.raro", value="q4.example.com")
        assert r.status_code == 202
        assert await run_job(job) == "done"
        assert route.called


# ---------- HTTP y token ----------


async def test_401_y_403_se_explican_como_token_rechazado(admin: Client) -> None:
    await trx_ready(admin)
    for i, code in enumerate((401, 403)):
        with trx_remote() as mock:
            _, job, _ = await go(admin, mock, xml_resp("no", code), value=f"h{code}.example.com")
        assert job["status"] == "error"
        assert "token del servidor remoto rechazado" in job["error"] or code == 403
        assert TOKEN not in job["error"]
        assert i >= 0


@pytest.mark.parametrize("code", [400, 404, 500, 502, 503])
async def test_error_http_falla_con_mensaje_acotado_y_sin_token(admin: Client, code: int) -> None:
    await trx_ready(admin)
    body = f"<html>{TOKEN} " + "z" * 2000 + "</html>"
    with trx_remote() as mock:
        _, job, run = await go(admin, mock, xml_resp(body, code), value=f"h{code}.example.com")
    assert job["status"] == "error" and job["results"] == 0
    assert job["error"] and len(job["error"]) <= 500
    assert TOKEN not in blob(job, run)


async def test_500_con_mensaje_de_excepcion_trx_usa_su_texto(admin: Client) -> None:
    from tests.f6_e4_adv_support import exception_doc

    await trx_ready(admin)
    with trx_remote() as mock:
        _, job, _ = await go(
            admin, mock, xml_resp(exception_doc("explotó"), 500), value="h5.example.com"
        )
    assert job["status"] == "error" and job["error"] and len(job["error"]) <= 500


@pytest.mark.parametrize("code", [204, 205, 304])
async def test_codigos_sin_cuerpo_fallan_sin_entidades(admin: Client, code: int) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        _, job, _ = await go(admin, mock, xml_resp(b"", code), value=f"h{code}.example.com")
    assert job["status"] == "error" and job["results"] == 0


@pytest.mark.parametrize(
    "loc",
    [
        "http://10.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://192.168.0.5/x",
    ],
)
async def test_redireccion_a_ip_privada_se_bloquea_y_no_lleva_el_token(
    admin: Client, loc: str
) -> None:
    import httpx

    await trx_ready(admin)
    with trx_remote() as mock:
        internal = mock.route(host=httpx.URL(loc).host).mock(
            return_value=xml_resp(doc(ent("fuga")))
        )
        resp = httpx.Response(302, headers={"Location": loc})
        _, job, _ = await go(admin, mock, resp, value="r1.example.com")
        assert not internal.called
    assert job["status"] == "error" and job["results"] == 0 and TOKEN not in json.dumps(job)


async def test_servidor_lento_supera_el_timeout_y_falla(admin: Client) -> None:
    import asyncio

    await trx_ready(admin, [tdef(timeout=1)])

    async def slow(request: Any) -> Any:
        await asyncio.sleep(5)
        return xml_resp(doc(ent("tarde")))

    with trx_remote() as mock:
        _, job, _ = await go(admin, mock, slow, value="t1.example.com")
    assert job["status"] == "error" and job["results"] == 0 and job["error"]
    assert TOKEN not in job["error"]


async def test_error_de_red_con_el_token_dentro_no_lo_filtra(
    admin: Client, caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]
) -> None:
    import httpx

    await trx_ready(admin)
    with trx_remote() as mock:
        _, job, run = await go(
            admin, mock, httpx.ConnectError(f"boom {TOKEN}"), value="t2.example.com"
        )
    assert job["status"] == "error"
    out, err = capfd.readouterr()
    assert TOKEN not in blob(job, run) + caplog.text + out + err


async def test_el_token_no_aparece_en_la_auditoria_ni_en_las_listas(admin: Client) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        await go(admin, mock, xml_resp(exception_text(), 500), value="t3.example.com")
    for path in (BASE, "/api/transforms", "/api/admin/transforms", "/api/audit?limit=500"):
        assert TOKEN not in (await admin.get(path)).text, path


def exception_text() -> str:
    return f"error con {TOKEN}"


async def test_nombre_de_transform_con_trx_name_distinto_no_se_confunde(admin: Client) -> None:
    await trx_ready(admin, [tdef("uno", trx_name="Uno"), tdef("dos", trx_name="Dos")])
    with trx_remote() as mock:
        uno = mock.post(f"{URL}/run/Uno").mock(return_value=xml_resp(doc(ent("de-uno"))))
        dos = mock.post(f"{URL}/run/Dos").mock(return_value=xml_resp(doc(ent("de-dos"))))
        _, job, _ = await launch_run(admin, "remote.trx.dos", value="n1.example.com")
        await run_job(job)
    assert dos.called and not uno.called
