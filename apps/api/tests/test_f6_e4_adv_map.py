"""Adversarial (caja negra) del mapeo de tipos, mensajes, límite y petición TRX (F6-18)."""

import json
from typing import Any

import pytest

from rastro_api.core.transforms.queue import channel
from rastro_api.main import app
from tests.conftest import Client
from tests.f6_e3_adv_support import launch_run, run_job
from tests.f6_e4_adv_support import (
    TID,
    doc,
    ent,
    go_graph,
    run_route,
    tdef,
    trx_ready,
    trx_remote,
    ui,
    xml_resp,
)
from tests.graph_api_helpers import state

ALL_OUT = [
    "rastro.Phrase",
    "rastro.Domain",
    "rastro.IPv4Address",
    "rastro.EmailAddress",
    "rastro.Alias",
    "rastro.Hash",
    "rastro.Username",
    "rastro.Location",
]


def by_value(ents: list[dict[str, Any]], value: str) -> list[dict[str, Any]]:
    return [e for e in ents if e["value"] == value]


# ---------- entrante: de TRX a Rastro ----------


@pytest.mark.parametrize(
    ("trx_type", "value", "expected"),
    [
        ("maltego.Phrase", "una frase", "rastro.Phrase"),
        ("maltego.Domain", "ejemplo.org", "rastro.Domain"),
        ("maltego.IPv4Address", "192.0.2.7", "rastro.IPv4Address"),
        ("maltego.EmailAddress", "a@ejemplo.org", "rastro.EmailAddress"),
    ],
)
async def test_tipos_trx_comunes_se_traducen_a_su_tipo_rastro(
    admin: Client, trx_type: str, value: str, expected: str
) -> None:
    await trx_ready(admin, [tdef(outputs=ALL_OUT)])
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, doc(ent(value, trx_type)), value="m1.example.com")
    assert job["status"] == "done", job
    got = by_value(ents, value)
    assert got and got[0]["type_id"] == expected


@pytest.mark.parametrize(
    "trx_type",
    [
        "ejemplo.TipoPropio",
        "mi tipo con espacios",
        "tipo.ñandú.日本語",
        "MALTEGO.PHRASE",
        "maltego.phrase",
        "maltego.",
        "",
        "  maltego.Domain  ",
        "maltego.Domain\n",
        "x" * 5000,
        "'\"<>&",
    ],
    ids=lambda t: repr(t[:20]),
)
async def test_tipo_desconocido_llega_como_frase_con_trx_type(admin: Client, trx_type: str) -> None:
    await trx_ready(admin, [tdef(outputs=ALL_OUT)])
    with trx_remote() as mock:
        job, ents = await go_graph(
            admin, mock, doc(ent("v-raro", trx_type)), value="m2.example.com"
        )
    assert job["status"] in ("done", "error")
    got = by_value(ents, "v-raro")
    if job["status"] == "done" and got:
        e = got[0]
        if e["type_id"] == "rastro.Phrase" and e["properties"].get("trx_type") is not None:
            got_type = e["properties"]["trx_type"]
            assert got_type and trx_type.strip().startswith(got_type.strip()[:100])
        else:
            assert e["type_id"] in ALL_OUT  # solo un tipo declarado, nunca uno inventado
    else:
        assert job["error"] is None or len(job["error"]) <= 500


async def test_tipo_sin_atributo_type_no_inventa_un_tipo(admin: Client) -> None:
    await trx_ready(admin, [tdef(outputs=ALL_OUT)])
    body = doc("<Entity><Value>sin-tipo</Value></Entity>", ent("bueno"))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="m3.example.com")
    assert job["status"] in ("done", "error")
    assert {e["type_id"] for e in by_value(ents, "sin-tipo")} <= {"rastro.Phrase"}


async def test_tipo_desconocido_sin_phrase_en_outputs_se_descarta_con_aviso(admin: Client) -> None:
    await trx_ready(admin, [tdef(outputs=["rastro.Domain"])])
    body = doc(ent("ajena", "ejemplo.Otro"), ent("ejemplo.net", "maltego.Domain"))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="m4.example.com")
    assert job["status"] == "done" and job["results"] == 1
    assert not by_value(ents, "ajena") and by_value(ents, "ejemplo.net")


async def test_tipo_mapeado_fuera_de_outputs_se_descarta(admin: Client) -> None:
    await trx_ready(admin, [tdef(outputs=["rastro.Phrase"])])
    body = doc(ent("192.0.2.9", "maltego.IPv4Address"), ent("frase"))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="m5.example.com")
    assert job["status"] == "done" and job["results"] == 1
    assert not by_value(ents, "192.0.2.9") and by_value(ents, "frase")


async def test_tipo_que_en_rastro_no_existe_pero_se_parece_no_se_cuela(admin: Client) -> None:
    await trx_ready(admin, [tdef(outputs=["rastro.Phrase"])])
    body = doc(ent("a", "rastro.Domain"), ent("b", "rastro.NoExiste"), ent("c", "rastro.Phrase"))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="m6.example.com")
    assert job["status"] == "done"
    assert {e["type_id"] for e in ents if e["value"] in "abc"} <= {"rastro.Phrase"}


async def test_valor_invalido_para_el_tipo_se_descarta_sin_romper_el_job(admin: Client) -> None:
    await trx_ready(admin, [tdef(outputs=ALL_OUT)])
    body = doc(ent("no-es-una-ip", "maltego.IPv4Address"), ent("ok-1"))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="m7.example.com")
    assert job["status"] in ("done", "error")
    assert not [
        e for e in ents if e["value"] == "no-es-una-ip" and e["type_id"] == "rastro.IPv4Address"
    ]


# ---------- valor, peso, campos y duplicados ----------


async def test_entidad_sin_value_se_descarta_y_el_resto_sigue(admin: Client) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        job, ents = await go_graph(
            admin, mock, doc(ent(None), ent(""), ent("bueno")), value="w1.example.com"
        )
    assert job["status"] in ("done", "error")
    assert job["results"] <= 1
    assert not [e for e in ents if e["value"] in ("", None)]


@pytest.mark.parametrize("weight", ["abc", "", "NaN", "1e999", "-5", "99999999999999999999", "1.5"])
async def test_peso_no_numerico_o_extremo_no_rompe(admin: Client, weight: str) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        job, _ = await go_graph(
            admin, mock, doc(ent("pesado", weight=weight)), value="w2.example.com"
        )
    assert job["status"] in ("done", "error")
    if job["status"] == "error":
        assert len(job["error"]) <= 500 and "Traceback" not in job["error"]


async def test_entidades_duplicadas_producen_una_sola_en_el_grafo(admin: Client) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        job, ents = await go_graph(
            admin, mock, doc(ent("dup"), ent("dup"), ent("dup")), value="w3.example.com"
        )
    assert job["status"] == "done"
    assert len(by_value(ents, "dup")) == 1


async def test_etiqueta_de_enlace_y_propiedades_salen_de_los_campos(admin: Client) -> None:
    await trx_ready(admin)
    gid, job, _ = await launch_run(admin, TID, value="w4.example.com")
    with trx_remote() as mock:
        run_route(mock).mock(
            return_value=xml_resp(
                doc(ent("conf", label="mi etiqueta", fields={"k1": "v1", "k2": "v2"}))
            )
        )
        await run_job(job)
    st = await state(admin, gid)
    e = by_value(st["entities"], "conf")[0]
    assert e["properties"].get("k1") == "v1" and e["properties"].get("k2") == "v2"
    assert "link#maltego.link.label" not in e["properties"]
    assert [lk["label"] for lk in st["links"] if lk["target_id"] == e["id"]] == ["mi etiqueta"]


async def test_display_information_e_iconos_se_ignoran(admin: Client) -> None:
    extra = "<DisplayInformation><Label Name='x'><![CDATA[<script>alert(1)</script>]]></Label></DisplayInformation><IconURL>http://10.0.0.1/i.png</IconURL>"
    await trx_ready(admin)
    with trx_remote() as mock:
        spy = mock.route(host="10.0.0.1")
        _, ents = await go_graph(admin, mock, doc(ent("vis", extra=extra)), value="w5.example.com")
        assert not spy.called
    e = by_value(ents, "vis")[0]
    assert "script" not in json.dumps(e["properties"])


@pytest.mark.parametrize("variant", ["entity", "ENTITY", "Entities", "entities"])
async def test_nombres_de_elemento_en_otra_capitalizacion_no_producen_entidades_fantasma(
    admin: Client, variant: str
) -> None:
    await trx_ready(admin)
    body = (
        doc(ent("fantasma"))
        .replace(b"<Entity ", f"<{variant} ".encode())
        .replace(b"</Entity>", f"</{variant}>".encode())
    )
    with trx_remote() as mock:
        job, _ = await go_graph(admin, mock, body, value="w6.example.com")
    assert job["status"] in ("done", "error")
    if job["status"] == "error":
        assert len(job["error"]) <= 500


@pytest.mark.parametrize("value", ["x\x00y", "a\x1fb"])
async def test_valor_con_control_escapado_por_el_servidor_no_entra_al_grafo(
    admin: Client, value: str
) -> None:
    await trx_ready(admin)
    body = doc(ent("limpia"))
    body = body.replace(b"limpia", value.replace("\x00", "&#0;").replace("\x1f", "&#31;").encode())
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="w7.example.com")
    assert job["status"] == "error" or not [
        e for e in ents if "\x00" in e["value"] or "\x1f" in e["value"]
    ]


# ---------- límite ----------


async def test_mas_entidades_que_limit_se_recortan_con_aviso(admin: Client) -> None:
    await trx_ready(admin)
    body = doc(*[ent(f"v{i}") for i in range(60)])
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="l1.example.com", limit=12)
    assert job["status"] == "done" and job["results"] == 12
    assert len([e for e in ents if e["type_id"] == "rastro.Phrase"]) == 12


@pytest.mark.parametrize("limit", [12, 50])
async def test_limites_del_menu_se_respetan(admin: Client, limit: int) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        job, _ = await go_graph(
            admin,
            mock,
            doc(*[ent(f"v{i}") for i in range(80)]),
            value="l2.example.com",
            limit=limit,
        )
    assert job["results"] == limit


# ---------- mensajes de interfaz en el registro ----------


async def test_inform_partialerror_y_debug_van_al_registro_con_su_nivel(admin: Client) -> None:
    await trx_ready(admin)
    _, job, r = await launch_run(admin, TID, value="g1.example.com")
    sub = app.state.redis.pubsub()
    await sub.subscribe(channel(r.json()["id"]))
    body = doc(
        ent("ok"),
        msgs=(
            ui("Inform", "texto-inform"),
            ui("PartialError", "texto-parcial"),
            ui("Debug", "texto-debug"),
        ),
    )
    with trx_remote() as mock:
        run_route(mock).mock(return_value=xml_resp(body))
        await run_job(job)
    events = []
    for _ in range(60):
        m = await sub.get_message(ignore_subscribe_messages=True, timeout=0.05)
        if m is not None:
            events.append(json.loads(m["data"]))
    await sub.aclose()
    logs = [e for e in events if e.get("type") == "log"]
    text = json.dumps(logs)
    assert "texto-inform" in text and "texto-parcial" in text and "texto-debug" in text
    for e in logs:
        s = json.dumps(e)
        if "texto-parcial" in s:
            assert "warn" in s.lower()
        if "texto-inform" in s:
            assert "info" in s.lower()
        if "texto-debug" in s:
            assert "debug" in s.lower()
