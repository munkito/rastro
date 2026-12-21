"""Webhooks de aviso (F5-20; docs/api/F5.md §6.2): alta con el secreto una vez, rotar, probar,
borrar, SSRF, firma, reintentos y que el secreto no salga por ningún sitio."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from arq.connections import ArqRedis
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.machines import notify, webhooks
from rastro_api.core.transforms import cache
from rastro_api.db.base import get_engine
from rastro_api.db.notification_models import NotificationWebhook
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.webhook_job import DELAYS, deliver_webhook
from tests.conftest import AuditReader, Client, MakeClient
from tests.machine_run_fixtures import create_machine, graph_dns
from tests.schedule_fixtures import WATCH_MACHINE, Receiver, Watch, schedule_body, watch

__all__ = ["watch"]
BASE = "/api/admin/webhooks"


async def _create(admin: Client, url: str = "https://hooks.example/x?token=abc", **kw: Any) -> Any:
    r = await admin.post(BASE, json={"name": "SOC", "url": url, **kw})
    assert r.status_code == 201, r.text
    return r.json()


async def test_alta_rotar_editar_borrar_y_el_secreto_una_vez(
    admin: Client, audit_log: AuditReader, capfd: pytest.CaptureFixture[str]
) -> None:
    w = await _create(admin)
    first = w["secret"]
    assert len(first) >= 43 and w["last_status"] is None and w["enabled"] is True
    [listed] = (await admin.get(BASE)).json()
    assert "secret" not in listed and first not in json.dumps(listed)
    assert listed["url"] == "https://hooks.example/x?token=abc"
    r = await admin.post(f"{BASE}/{w['id']}/rotate")
    second = r.json()["secret"]
    assert r.status_code == 200 and second != first
    async with AsyncSession(get_engine()) as db:
        row = await db.get(NotificationWebhook, uuid.UUID(w["id"]))
        assert row is not None and first not in row.secret_enc and second not in row.secret_enc
        assert webhooks.get_secret(master_key(), row) == second
    r = await admin.patch(f"{BASE}/{w['id']}", json={"name": "SOC 2", "enabled": False})
    assert r.status_code == 200 and r.json()["name"] == "SOC 2" and "secret" not in r.json()
    assert (await admin.delete(f"{BASE}/{w['id']}")).status_code == 204
    assert (await admin.delete(f"{BASE}/{w['id']}")).status_code == 404
    entries = [e for e in await audit_log() if e["action"].startswith("webhook.")]
    assert {e["action"] for e in entries} == {
        "webhook.created", "webhook.rotated", "webhook.updated", "webhook.deleted",
    }  # fmt: skip
    text = json.dumps(entries)
    assert first not in text and second not in text and "token=abc" not in text
    assert entries[0]["details"]["host"] == "hooks.example"
    logs = "".join(capfd.readouterr())
    assert first not in logs and second not in logs


async def test_validacion_y_nombre_unico(admin: Client) -> None:
    await _create(admin)
    r = await admin.post(BASE, json={"name": "SOC", "url": "https://otro.example"})
    assert (r.status_code, r.json()["detail"]) == (409, "name_taken")
    for url in ("ftp://x.example/", "https://u:p@x.example/", "https://x.example/#f",
                "notaurl", "https://x.example/\n", "https://" + "a" * 2050):  # fmt: skip
        r = await admin.post(BASE, json={"name": "Otro", "url": url})
        assert r.status_code == 422, url
        assert url not in r.text
    r = await admin.post(BASE, json={"name": "Otro", "url": "https://x.example", "secret": "s"})
    assert r.status_code == 422


async def test_solo_admin_y_lista_de_eleccion(admin: Client, make_user: MakeClient) -> None:
    w = await _create(admin)
    ana = await make_user("ana")
    assert (await ana.get(BASE)).status_code == 403
    assert (await ana.post(BASE, json={"name": "X", "url": "https://x.example"})).status_code == 403
    for path in (f"{BASE}/{w['id']}/rotate", f"{BASE}/{w['id']}/test"):
        assert (await ana.post(path)).status_code == 403
    assert (await ana.delete(f"{BASE}/{w['id']}")).status_code == 403
    assert (await ana.get("/api/webhooks")).json() == [
        {"id": w["id"], "name": "SOC", "enabled": True}
    ]


BLOCKED = "destino bloqueado (dirección interna o reservada)"


@pytest.mark.parametrize("host", ["169.254.169.254", "10.0.0.5"])
async def test_probar_contra_redes_internas_se_bloquea(admin: Client, host: str) -> None:
    w = await _create(admin, url=f"http://{host}/latest/meta-data/")
    r = await admin.post(f"{BASE}/{w['id']}/test")
    assert r.status_code == 200, r.text
    # sin la dirección: last_error nunca lleva nada de la URL (docs/api/F5.md §6.2)
    assert r.json() == {"ok": False, "status": None, "error": BLOCKED}
    [listed] = (await admin.get(BASE)).json()
    assert listed["last_error"] == BLOCKED and listed["last_at"]


@pytest.mark.parametrize("host", ["169.254.169.254", "10.0.0.5"])
async def test_entrega_del_worker_a_redes_internas_se_bloquea(host: str) -> None:
    secret = webhooks.new_secret()
    res = await webhooks.post(f"http://{host}/", secret, "test", b"{}", allow=(), timestamp=1)
    assert (res.ok, res.status) == (False, None) and res.error == BLOCKED


async def test_firma_con_un_receptor_de_prueba() -> None:
    secret = webhooks.new_secret()
    body = notify.body("test", datetime(2026, 12, 21, tzinfo=UTC), webhook_id="w")
    async with Receiver() as rx:
        res = await webhooks.post(
            rx.url, secret, "test", body.encode(), allow=("127.0.0.1/32",), timestamp=1766300000
        )
    assert res == webhooks.Result(True, 200, None)
    [req] = rx.requests
    assert req.body == body.encode() and req.head["content-type"] == "application/json"
    assert req.head["x-rastro-timestamp"] == "1766300000"
    signed = b"1766300000." + req.body
    good = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    assert req.head["x-rastro-signature"] == f"sha256={good}"
    bad = hmac.new(b"otro", signed, hashlib.sha256).hexdigest()
    assert req.head["x-rastro-signature"] != f"sha256={bad}"
    assert secret not in json.dumps(req.head) and secret.encode() not in req.body


async def test_sin_lista_de_permitidos_ni_la_local_se_alcanza() -> None:
    async with Receiver() as rx:
        res = await webhooks.post(rx.url, "s", "test", b"{}", allow=(), timestamp=1)
    assert not res.ok and rx.requests == []


async def test_reintentos_con_espera_creciente_y_estado_en_la_fila(admin: Client) -> None:
    async with Receiver(status=500) as rx:
        w = await _create(admin, url=rx.url)
        ctx = {"redis": app.state.arq, "master": master_key(), "allow": ("127.0.0.1/32",)}
        pool: ArqRedis = app.state.arq
        for attempt in range(len(DELAYS) + 1):
            out = await deliver_webhook(ctx, "d1", w["id"], "test", '{"event":"test"}', attempt)
            assert out == "failed"
        jobs = {j.job_id: j for j in await pool.queued_jobs()}
    assert set(jobs) == {f"wh:d1:{n}" for n in (1, 2, 3)}  # el último intento no se reencola
    assert [jobs[f"wh:d1:{n}"].args[-1] for n in (1, 2, 3)] == [1, 2, 3]
    assert len(rx.requests) == 4
    [listed] = (await admin.get(BASE)).json()
    assert listed["last_status"] == 500 and listed["last_error"] == "HTTP 500"


async def test_desactivado_no_se_entrega(admin: Client) -> None:
    async with Receiver() as rx:
        w = await _create(admin, url=rx.url)
        await admin.patch(f"{BASE}/{w['id']}", json={"enabled": False})
        ctx = {"redis": app.state.arq, "master": master_key(), "allow": ("127.0.0.1/32",)}
        assert await deliver_webhook(ctx, "d", w["id"], "test", "{}") == "dropped"
    assert rx.requests == []


async def test_borrar_deja_las_programaciones_sin_webhook(
    watch: Watch, admin: Client, make_user: MakeClient
) -> None:
    w = await _create(admin)
    ana = await make_user("ana")
    ref = await create_machine(ana, WATCH_MACHINE)
    gid, ids = await graph_dns(ana, "www.ejemplo.com")
    r = await ana.post(
        f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, webhook_id=w["id"])
    )
    assert r.status_code == 201 and r.json()["webhook_id"] == w["id"]
    assert (await admin.delete(f"{BASE}/{w['id']}")).status_code == 204
    assert (await ana.get(f"/api/schedules/{r.json()['id']}")).json()["webhook_id"] is None


async def test_rotar_la_clave_maestra_recifra_los_secretos(admin: Client) -> None:
    w = await _create(admin)
    new = b"\x07" * 32
    async with AsyncSession(get_engine()) as db:
        assert await webhooks.rotate_master(db, master_key(), new) == 1
        row = await db.get(NotificationWebhook, uuid.UUID(w["id"]))
        assert row is not None and webhooks.get_secret(new, row) == w["secret"]
        await db.rollback()


async def test_cache_not_before() -> None:
    key = "k-" + uuid.uuid4().hex
    async with AsyncSession(get_engine()) as db:
        t0 = datetime(2026, 12, 21, 7, tzinfo=UTC)
        await cache.put(db, key, "t", [], ttl=86400, now=t0)
        assert await cache.get_entry(db, key, now=t0) is not None
        assert await cache.get_entry(db, key, now=t0, not_before=t0) is not None
        later = t0.replace(hour=8)
        assert await cache.get_entry(db, key, now=later, not_before=later) is None
        await db.rollback()
