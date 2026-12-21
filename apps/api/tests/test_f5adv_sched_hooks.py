"""Adversariales F5 · E6: secreto, firma, rotación, estado de entrega y API de admin de webhooks
(F5-21; F5.md §6.2). Caja negra."""

import asyncio
import json
import uuid
from datetime import UTC, datetime

import pytest
from pytest import CaptureFixture

from rastro_api.core.machines import notify
from rastro_worker.webhook_job import DELAYS, deliver_webhook
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_sched_support import (
    SECRET_RE,
    Raw,
    canonical,
    closed_port_url,
    job_ctx,
    mk_hook,
    secret_bytes,
    signature_ok,
)
from tests.schedule_fixtures import Receiver

BASE = "/api/admin/webhooks"
TOKEN = "TOKENCENTINELA-9f3a"
AT = datetime(2026, 12, 21, 7, tzinfo=UTC)


def _body(wid: str) -> str:
    return notify.body("test", AT, webhook_id=wid)


async def _deliver(wid: str, attempt: int = 0) -> str:
    out = await deliver_webhook(
        job_ctx(), f"d{uuid.uuid4().hex[:6]}", wid, "test", _body(wid), attempt
    )
    return str(out)


async def _last(admin: Client) -> dict[str, object]:
    [w] = (await admin.get(BASE)).json()
    return dict(w)


async def test_el_secreto_son_32_bytes_y_distinto_en_cada_alta(admin: Client) -> None:
    a, b = (
        await mk_hook(admin, "https://a.example/", "A"),
        await mk_hook(admin, "https://a.example/", "B"),
    )
    for w in (a, b):
        assert SECRET_RE.match(w["secret"]) and len(secret_bytes(w["secret"])) == 32
    assert a["secret"] != b["secret"]
    assert {"id", "name", "url", "enabled", "last_status", "last_error", "last_at"} <= set(a)


async def test_el_secreto_no_sale_por_ningun_sitio(
    admin: Client, make_user: MakeClient, audit_log: AuditReader, capfd: CaptureFixture[str]
) -> None:
    ana = await make_user("ana")
    w = await mk_hook(admin, f"https://hooks.example/x?token={TOKEN}")
    s1 = w["secret"]
    s2 = (await admin.post(f"{BASE}/{w['id']}/rotate")).json()["secret"]
    seen = [
        (await admin.get(BASE)).text,
        (await ana.get("/api/webhooks")).text,
        (await admin.patch(f"{BASE}/{w['id']}", json={"name": "SOC2"})).text,
        (await admin.post(f"{BASE}/{w['id']}/test")).text,
        json.dumps(await audit_log()),
        capfd.readouterr().out + capfd.readouterr().err,
    ]
    for text in seen:
        assert s1 not in text and s2 not in text
    assert all(TOKEN not in seen[i] for i in (1, 3, 4, 5))  # ni la URL, salvo para el admin
    assert (await admin.get(f"{BASE}/{w['id']}")).status_code in (404, 405)


async def test_rotar_invalida_la_firma_anterior(admin: Client) -> None:
    async with Receiver() as rx:
        w = await mk_hook(admin, rx.url)
        old = w["secret"]
        assert await _deliver(w["id"]) != "dropped"
        new = (await admin.post(f"{BASE}/{w['id']}/rotate")).json()["secret"]
        assert new != old
        await _deliver(w["id"])
    first, second = rx.requests
    assert signature_ok(old, first) and not signature_ok(new, first)
    assert signature_ok(new, second) and not signature_ok(old, second)


async def test_firma_sobre_timestamp_y_cuerpo_exactos(admin: Client) -> None:
    async with Receiver() as rx:
        w = await mk_hook(admin, rx.url)
        await _deliver(w["id"])
    [req] = rx.requests
    assert req.head["x-rastro-event"] == "test" and req.head["content-type"] == "application/json"
    assert req.head["x-rastro-timestamp"].isdigit()
    assert req.head["x-rastro-signature"].startswith("sha256=")
    assert signature_ok(w["secret"], req) and canonical(req.body)
    forged = type(req)({**req.head, "x-rastro-timestamp": "1"}, req.body)
    assert not signature_ok(w["secret"], forged)  # otro timestamp, otra firma
    forged = type(req)(req.head, req.body + b" ")
    assert not signature_ok(w["secret"], forged)
    assert json.loads(req.body)["event"] == "test" and json.loads(req.body)["webhook_id"] == w["id"]


async def test_rotaciones_concurrentes_dejan_un_secreto_valido(admin: Client) -> None:
    w = await mk_hook(admin, "https://a.example/")
    rs = await asyncio.gather(*[admin.post(f"{BASE}/{w['id']}/rotate") for _ in range(6)])
    assert {r.status_code for r in rs} == {200}
    secrets = [r.json()["secret"] for r in rs]
    assert len(set(secrets)) == 6 and w["secret"] not in secrets
    async with Receiver() as rx:
        await admin.patch(f"{BASE}/{w['id']}", json={"url": rx.url})
        await _deliver(w["id"])
    assert sum(signature_ok(s, rx.requests[0]) for s in secrets) == 1


async def test_last_error_nunca_lleva_url_ni_respuesta(admin: Client) -> None:
    leak = b"RESPUESTA-CENTINELA-" + TOKEN.encode()
    cases = {
        "5xx": Raw(500, body=leak),
        "404": Raw(404, body=leak),
        "redir": Raw(302, {"Location": f"http://127.0.0.1:1/?t={TOKEN}"}, leak),
    }
    for name, srv in cases.items():
        async with srv:
            url = srv.url + f"?token={TOKEN}"
            w = await mk_hook(admin, url, name)
            assert await _deliver(w["id"]) == "failed"
            row = next(x for x in (await admin.get(BASE)).json() if x["id"] == w["id"])
            err = str(row["last_error"])
            assert TOKEN not in err and "RESPUESTA" not in err and "127.0.0.1" not in err, name
            assert row["last_at"] and row["last_error"], name
    assert (
        next(x for x in (await admin.get(BASE)).json() if x["name"] == "5xx")["last_error"]
        == "HTTP 500"
    )
    w = await mk_hook(admin, closed_port_url() + f"?token={TOKEN}", "cerrado")
    assert await _deliver(w["id"]) == "failed"
    row = next(x for x in (await admin.get(BASE)).json() if x["id"] == w["id"])
    assert (
        row["last_error"]
        and TOKEN not in row["last_error"]
        and "127.0.0.1" not in row["last_error"]
    )
    r = await admin.post(f"{BASE}/{w['id']}/test")
    assert r.status_code == 200 and TOKEN not in r.text and "127.0.0.1" not in r.text


@pytest.mark.parametrize("status", [200, 201, 202, 204, 299])
async def test_cualquier_2xx_es_exito(admin: Client, status: int) -> None:
    async with Raw(status) as srv:
        w = await mk_hook(admin, srv.url)
        await _deliver(w["id"])
    row = await _last(admin)
    assert (row["last_status"], row["last_error"]) == (status, None)


@pytest.mark.parametrize("status", [100, 199, 300, 304, 400, 401, 403, 404, 410, 429, 500, 503])
async def test_cualquier_otro_estado_es_fallo_y_se_reintenta(admin: Client, status: int) -> None:
    async with Raw(status) as srv:
        w = await mk_hook(admin, srv.url)
        out = await _deliver(w["id"])
    assert out == "failed"
    row = await _last(admin)
    assert row["last_error"] is not None and row["last_status"] in (status, None)


async def test_exito_tras_fallo_limpia_el_error(admin: Client) -> None:
    async with Raw(500) as srv:
        w = await mk_hook(admin, srv.url)
        await _deliver(w["id"])
        assert (await _last(admin))["last_error"] == "HTTP 500"
        srv.status = 200
        await _deliver(w["id"])
    row = await _last(admin)
    assert (row["last_status"], row["last_error"]) == (200, None)


async def test_espera_creciente_y_tope_de_tres_reintentos(admin: Client) -> None:
    assert list(DELAYS) == [30, 120, 600]
    async with Raw(500) as srv:
        w = await mk_hook(admin, srv.url)
        outs = [await _deliver(w["id"], n) for n in range(5)]
    assert outs[:4] == ["failed"] * 4
    from rastro_api.main import app

    queued = [j for j in await app.state.arq.queued_jobs() if j.function == "deliver_webhook"]
    assert len(queued) <= 3  # nunca más de 3 reintentos pendientes


async def test_desactivado_y_borrado_no_se_entregan(admin: Client) -> None:
    async with Receiver() as rx:
        w = await mk_hook(admin, rx.url)
        await admin.patch(f"{BASE}/{w['id']}", json={"enabled": False})
        assert await _deliver(w["id"]) == "dropped"
        await admin.patch(f"{BASE}/{w['id']}", json={"enabled": True})
        await admin.delete(f"{BASE}/{w['id']}")
        out = await _deliver(w["id"])
        assert out != "ok" and rx.requests == []
        assert await _deliver(str(uuid.uuid4())) != "ok"


async def test_la_entrega_no_se_audita(admin: Client, audit_log: AuditReader) -> None:
    async with Receiver() as rx:
        w = await mk_hook(admin, rx.url)
        await _deliver(w["id"])
        await admin.post(f"{BASE}/{w['id']}/test")
    actions = {e["action"] for e in await audit_log() if e["action"].startswith("webhook.")}
    assert actions <= {"webhook.created", "webhook.tested"}


async def test_auditoria_solo_con_nombre_y_host(admin: Client, audit_log: AuditReader) -> None:
    w = await mk_hook(admin, f"https://hooks.example:8443/a/b?token={TOKEN}")
    await admin.patch(f"{BASE}/{w['id']}", json={"url": f"https://otro.example/p?token={TOKEN}"})
    await admin.post(f"{BASE}/{w['id']}/test")
    await admin.delete(f"{BASE}/{w['id']}")
    text = json.dumps([e for e in await audit_log() if e["action"].startswith("webhook.")])
    assert TOKEN not in text and "/a/b" not in text and "https://" not in text
    acts = {e["action"] for e in await audit_log()}
    assert {"webhook.created", "webhook.updated", "webhook.tested", "webhook.deleted"} <= acts


async def test_nombre_unico_limites_y_campos_extra(admin: Client) -> None:
    await mk_hook(admin, "https://a.example/", "uno")
    for name in ("", "x" * 65, "   "):
        r = await admin.post(BASE, json={"name": name, "url": "https://b.example/"})
        assert r.status_code == 422, repr(name)
    assert (
        await admin.post(BASE, json={"name": "x" * 64, "url": "https://b.example/"})
    ).status_code == 201
    r = await admin.post(BASE, json={"name": "uno", "url": "https://b.example/"})
    assert (r.status_code, r.json()["detail"]) == (409, "name_taken")
    other = await mk_hook(admin, "https://c.example/", "dos")
    r = await admin.patch(f"{BASE}/{other['id']}", json={"name": "uno"})
    assert r.status_code == 409
    assert (await admin.patch(f"{BASE}/{other['id']}", json={"name": "dos"})).status_code == 200
    for extra in ({"secret": "mio"}, {"id": str(uuid.uuid4())}, {"last_status": 200}):
        r = await admin.patch(f"{BASE}/{other['id']}", json=extra)
        assert r.status_code in (200, 422)
    rot = (await admin.post(f"{BASE}/{other['id']}/rotate")).json()["secret"]
    assert rot != "mio"


async def test_alta_concurrente_con_el_mismo_nombre(admin: Client) -> None:
    rs = await asyncio.gather(
        *[admin.post(BASE, json={"name": "carrera", "url": "https://a.example/"}) for _ in range(6)]
    )
    codes = sorted(r.status_code for r in rs)
    assert codes == [201] + [409] * 5, codes


async def test_ids_mal_formados_y_ajenos_no_dan_500(admin: Client) -> None:
    for wid in ("no-es-uuid", str(uuid.uuid4()), "0" * 40, "%00", "1; DROP TABLE users"):
        for call in (
            admin.patch(f"{BASE}/{wid}", json={"name": "x"}),
            admin.post(f"{BASE}/{wid}/rotate"),
            admin.post(f"{BASE}/{wid}/test"),
            admin.delete(f"{BASE}/{wid}"),
        ):
            assert (await call).status_code in (404, 422), wid


async def test_lista_de_eleccion_solo_id_nombre_y_estado(
    admin: Client, make_user: MakeClient, anon: Client
) -> None:
    on = await mk_hook(admin, f"https://a.example/?t={TOKEN}", "activo")
    off = await mk_hook(admin, "https://b.example/", "apagado")
    await admin.patch(f"{BASE}/{off['id']}", json={"enabled": False})
    ana = await make_user("ana")
    r = await ana.get("/api/webhooks")
    assert r.status_code == 200
    assert all(set(x) == {"id", "name", "enabled"} for x in r.json())
    assert {x["id"]: x["enabled"] for x in r.json()} == {on["id"]: True, off["id"]: False}
    assert TOKEN not in r.text and "a.example" not in r.text
    assert (await anon.get("/api/webhooks")).status_code == 401
    for path in (BASE, f"{BASE}/{on['id']}/rotate"):
        assert (await anon.get(path)).status_code in (401, 405)
    assert (await anon.post(f"{BASE}/{on['id']}/test")).status_code == 401
    for role in ("viewer", "auditor"):
        c = await make_user(f"u_{role}", role)
        assert (await c.get(BASE)).status_code == 403
        assert (await c.post(f"{BASE}/{on['id']}/rotate")).status_code == 403
        assert set(next(iter((await c.get("/api/webhooks")).json()))) == {"id", "name", "enabled"}
