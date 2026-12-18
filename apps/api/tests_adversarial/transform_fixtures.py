"""Fixtures y utilidades de las pruebas adversariales de transforms F2 (caja negra, solo contrato F2.md)."""

import json
import os
import time

import helpers
import httpx
import pytest
from graph_helpers import BASE_URL, G, ent
from helpers import audit_entries

DNS_T = "core.dns.domain_to_ipv4"  # sin datos personales ni disclaimer; sobre DNSName/Domain
PD_T = "core.rdap.domain"  # personal_data=true y disclaimer
IP_T = "core.internetdb.ip"  # sobre IPv4Address
VICTIM_T = "core.dns.domain_to_ns"  # el que se toca en las pruebas de administración
BUSY = ("queued", "running")
WS_BASE = BASE_URL.replace("http", "ws", 1)
PUBLIC_ORIGIN = os.environ.get("RASTRO_TEST_ORIGIN", "https://localhost")
DROP = object()


class _RetryClient(httpx.Client):
    """Reintenta una vez si la conexión se cae antes de recibir respuesta (reset puntual, no un fallo de la API)."""

    def request(self, *a, **kw):
        try:
            return super().request(*a, **kw)
        except (httpx.ReadError, httpx.RemoteProtocolError, httpx.WriteError):
            return super().request(*a, **kw)


def _client() -> httpx.Client:
    """Como helpers.client() pero sin reutilizar conexiones inactivas (uvicorn las cierra a los 5 s)."""
    if not hasattr(helpers._local, "c"):
        helpers._local.c = _RetryClient(
            base_url=BASE_URL,
            timeout=60,
            follow_redirects=False,
            limits=httpx.Limits(keepalive_expiry=1),
        )
    return helpers._local.c


helpers.client = _client


class TG:
    """Un caso con su grafo y tres entidades de prueba; lanza ejecuciones y las cancela al acabar."""

    def __init__(self, g: G, case: dict, admin):
        self.g, self.case, self.admin, self.runs = g, case, admin, []
        ids, _ = g.add(
            ent("d", "rastro.Domain", "example.com"),
            ent("d2", "rastro.Domain", "example.org"),
            ent("i", "rastro.IPv4Address", "192.0.2.1"),
        )
        self.dom, self.dom2, self.ip = ids["d"], ids["d2"], ids["i"]

    @property
    def path(self):
        return f"/api/graphs/{self.g.gid}/runs"

    def body(self, tid=DNS_T, eids=None, **over):
        b = {
            "transform_id": tid,
            "entity_ids": [self.dom] if eids is None else eids,
            "limit": 12,
            "settings": {},
            "disclaimer_accepted": False,
        }
        b.update(over)
        return {k: v for k, v in b.items() if v is not DROP}

    def launch(self, tid=DNS_T, eids=None, api=None, **over):
        r = (api or self.g.api).post(self.path, json=self.body(tid, eids, **over))
        if r.status_code == 202:
            self.runs.append(r.json()["id"])
        return r

    def ok(self, tid=DNS_T, eids=None, api=None, **over):
        r = self.launch(tid, eids, api, **over)
        assert r.status_code == 202, f"{r.status_code}: {r.text[:400]}"
        return r.json()

    def n_runs_audited(self):
        return len(audit_entries(self.admin, case_id=self.case["id"], action="transform.run"))


@pytest.fixture
def make_tg(admin, analyst, make_case):
    made = []

    def _make(owner=None, **case_over):
        owner = owner or analyst
        case = make_case(owner, **case_over)
        r = owner.api.get(f"/api/cases/{case['id']}/graphs")
        assert r.status_code == 200, r.text
        t = TG(G(owner.api, case["id"], r.json()[0]["id"]), case, admin)
        made.append(t)
        return t

    yield _make
    for t in made:
        for rid in t.runs:
            admin.post(f"/api/runs/{rid}/cancel")
        end = time.time() + 20  # que el worker suelte la ejecución antes de borrar el caso
        for rid in t.runs:
            while time.time() < end:
                r = admin.get(f"/api/runs/{rid}")
                if r.status_code != 200 or r.json()["status"] not in BUSY:
                    break
                time.sleep(0.3)


@pytest.fixture
def tg(make_tg):
    return make_tg()


def wait_run(api, rid, timeout=90):
    """Espera a que la ejecución salga de queued/running; devuelve el cuerpo."""
    end = time.time() + timeout
    b = None
    while time.time() < end:
        r = api.get(f"/api/runs/{rid}")
        assert r.status_code == 200, r.text
        b = r.json()
        if b["status"] not in BUSY:
            return b
        time.sleep(0.4)
    pytest.fail(f"la ejecución {rid} no terminó en {timeout}s: {json.dumps(b)[:300]}")


def audit_text(admin, **params):
    return json.dumps(audit_entries(admin, **params), ensure_ascii=False)


def set_tx(admin, tid, **fields):
    return admin.put(f"/api/admin/transforms/{tid}", json=fields)


def admin_tx(admin, tid):
    r = admin.get("/api/admin/transforms")
    assert r.status_code == 200, r.text
    return next(t for t in r.json()["transforms"] if t["id"] == tid)


@pytest.fixture
def restore_tx(admin):
    """Devuelve al valor por defecto los ajustes de un transform al acabar la prueba."""
    touched = []

    def _touch(tid):
        touched.append(tid)
        return tid

    yield _touch
    for tid in touched:
        admin.put(
            f"/api/admin/transforms/{tid}",
            json={
                "enabled": None,
                "settings": {},
                "cache_ttl": None,
                "timeout": None,
                "user_daily_quota": None,
                "user_monthly_quota": None,
            },
        )
        admin.put(f"/api/admin/transforms/{tid}", json={"enabled": True})


# --- WebSocket ---


def ws_probe(rid, cookie, origin=PUBLIC_ORIGIN, timeout=10):
    """Abre /api/ws/runs/{rid}. Devuelve ('msg', dict) | ('close', código) | ('http', estado)."""
    from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus
    from websockets.sync.client import connect

    headers = {"Cookie": f"rastro_session={cookie}"} if cookie else {}
    try:
        ws = connect(
            f"{WS_BASE}/api/ws/runs/{rid}",
            additional_headers=headers,
            origin=origin,
            open_timeout=timeout,
        )
    except InvalidStatus as e:
        return "http", e.response.status_code
    except InvalidHandshake as e:  # pragma: no cover
        return "http", str(e)
    try:
        return "msg", json.loads(ws.recv(timeout=timeout))
    except ConnectionClosed as e:
        return "close", (e.rcvd.code if e.rcvd else None)
    finally:
        ws.close()


def ws_collect(rid, cookie, timeout=90):
    """Recibe mensajes hasta que el servidor cierra o llega done/cancelled."""
    from websockets.exceptions import ConnectionClosed
    from websockets.sync.client import connect

    msgs, end = [], time.time() + timeout
    ws = connect(
        f"{WS_BASE}/api/ws/runs/{rid}",
        additional_headers={"Cookie": f"rastro_session={cookie}"},
        origin=PUBLIC_ORIGIN,
        open_timeout=10,
    )
    try:
        while time.time() < end:
            m = json.loads(ws.recv(timeout=max(1, end - time.time())))
            msgs.append(m)
            if m.get("type") in ("done", "cancelled"):
                break
    except ConnectionClosed:
        pass
    finally:
        ws.close()
    return msgs
