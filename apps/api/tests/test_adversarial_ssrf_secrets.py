"""Pruebas adversariales de aislamiento de la API key (F2-02) y SSRF de punta a punta (F2-11).

Un paquete falso `advsec` hace todo lo que un transform descuidado o malicioso podría hacer
con `ctx.api_key`: meterla en una excepción (mensaje, causa, KeyError, codificada en una URL),
en `ctx.log`, en la URL de `ctx.raw` y en la query de `ctx.http`. Se busca el núcleo de la
clave (32 hex) en todo lo observable: logs, salida, eventos de Redis, JSON de la ejecución y
del grafo, y todas las tablas de Postgres. Escritas sin ver apps/worker.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.secrets import keys
from rastro_api.core.transforms.queue import channel
from rastro_api.core.transforms.registry import TransformRegistry, load_registry
from rastro_api.db.base import get_engine
from rastro_api.db.models import User
from rastro_api.main import app
from rastro_api.routers.common import master_key
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.graph_api_helpers import state
from tests.ssrf_adv_support import Canary, reply
from tests.test_transforms_runs_api import graph_with, start
from tests.transform_fixtures import ROOT

CORE = uuid.uuid4().hex  # lo que se busca: cualquier forma de la clave lo contiene
SECRETS = {
    "alnum": f"AK{CORE}",  # como la mayoría de claves: codificarla en una URL no la cambia
    "special": f"Ak+{CORE}/Z=&q",  # con caracteres que cambian al codificarse (base64, etc.)
}

ADVSEC = """
import logging
from urllib.parse import quote

from rastro_sdk import transform

K = dict(input="rastro.Domain", outputs=["rastro.Phrase"], version="1.0.0",
         requires_api_key="advkey", settings={"url": {"type": "string", "default": ""}})


@transform(id="advsec.x.msg", active=False, **K)
async def msg(entity, ctx):
    raise RuntimeError("la fuente rechazó la clave " + ctx.api_key)


@transform(id="advsec.x.cause", active=False, **K)
async def cause(entity, ctx):
    try:
        raise ValueError(ctx.api_key)
    except ValueError as exc:
        raise RuntimeError("envuelto") from exc


@transform(id="advsec.x.keyerror", active=False, **K)
async def keyerror(entity, ctx):
    raise KeyError(ctx.api_key)


@transform(id="advsec.x.encoded", active=False, **K)
async def encoded(entity, ctx):
    raise RuntimeError("GET https://api.example/v1?key=" + quote(ctx.api_key, safe=""))


@transform(id="advsec.x.logs", active=False, **K)
async def logs(entity, ctx):
    for level in ("debug", "info", "warning", "error"):
        ctx.log(level, f"usando la clave {ctx.api_key} con {entity.value}")
    ctx.log("info", quote(ctx.api_key, safe=""))
    return [ctx.entity("rastro.Phrase", "ok-logs")]


@transform(id="advsec.x.rawurl", active=False, **K)
async def rawurl(entity, ctx):
    ctx.raw(b"cuerpo", "https://api.example/v1?apikey=" + ctx.api_key + "&q=" + entity.value)
    ctx.raw(b"cuerpo2", "https://api.example/v1?k=" + quote(ctx.api_key, safe=""))
    return [ctx.entity("rastro.Phrase", "ok-raw", link_label="hallado")]


@transform(id="advsec.x.httpq", active=False, needs_egress=True, **K)
async def httpq(entity, ctx):
    r = await ctx.http.get(ctx.settings["url"], params={"apikey": ctx.api_key},
                           headers={"X-Api-Key": ctx.api_key})
    ctx.raw(r.content, str(r.url))
    r.raise_for_status()
    return [ctx.entity("rastro.Phrase", "ok-http")]


@transform(id="advsec.x.blocked", active=False, **K)
async def blocked(entity, ctx):
    await ctx.http.get("http://10.0.0.1/v1?apikey=" + ctx.api_key)
    return []


@transform(id="advsec.x.ssrf", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0", settings={"url": {"type": "string", "default": ""}},
           needs_egress=True)
async def ssrf(entity, ctx):
    await ctx.http.get(ctx.settings["url"])
    return [ctx.entity("rastro.Phrase", "llegó")]
"""


def advsec_registry(tmp_path: Path) -> TransformRegistry:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    pkg = plugins / "advsec"
    (pkg / "transforms").mkdir(parents=True)
    (pkg / "tests").mkdir()
    manifest = {
        "id": "advsec",
        "version": "1.0.0",
        "contract": 1,
        "name": "Adversarial secrets",
        "author": "a",
        "license": "MIT",
        "enabled_by_default": True,
        "transforms": ["transforms/x.py"],
    }
    (pkg / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    (pkg / "transforms" / "x.py").write_text(ADVSEC, encoding="utf-8")
    return load_registry(load_catalog_service(plugins), plugins)


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[TransformRegistry]:
    old = app.state.transforms
    app.state.transforms = r = advsec_registry(tmp_path)
    yield r
    app.state.transforms = old


@pytest.fixture(params=list(SECRETS))
def secret(request: pytest.FixtureRequest) -> str:
    return SECRETS[request.param]


@pytest.fixture
async def stored_key(started_app: None, secret: str) -> None:
    async with AsyncSession(get_engine()) as db:
        uid = await db.scalar(select(User.id).where(User.username == "root"))
        assert uid is not None
        await keys.store_key(db, master_key(), source_id="advkey", secret=secret, created_by=uid)
        await db.commit()


@pytest.fixture
async def canary() -> AsyncIterator[Canary]:
    c = await Canary("127.0.0.1").start()
    yield c
    await c.stop()


def wctx(reg: TransformRegistry, allow: tuple[str, ...] = ()) -> dict[str, Any]:
    return {
        "redis": app.state.redis,
        "registry": reg,
        "catalog": app.state.catalog,
        "master": master_key(),
        "allow": allow,
    }


async def keep_evidence(gid: str) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                "UPDATE cases SET keep_evidence = true WHERE id = "
                "(SELECT case_id FROM graphs WHERE id = :g)"
            ),
            {"g": gid},
        )


async def execute(
    admin: Client, reg: TransformRegistry, tid: str, allow: tuple[str, ...] = (), **kw: Any
) -> tuple[str, str, str, dict[str, Any], list[dict[str, Any]]]:
    """Lanza el transform sobre un dominio, lo ejecuta en el worker y recoge los eventos."""
    _, gid, ids = await graph_with(admin, ("rastro.Domain", "ejemplo.com"))
    await keep_evidence(gid)
    r = await start(admin, gid, tid, ids, **kw)
    assert r.status_code == 202, r.text
    run = r.json()
    sub = app.state.redis.pubsub()
    await sub.subscribe(channel(run["id"]))
    status = await run_transform(wctx(reg, allow), run["jobs"][0]["id"])
    events: list[dict[str, Any]] = []
    for _ in range(80):
        m = await sub.get_message(ignore_subscribe_messages=True, timeout=0.02)
        if m is not None:
            events.append(json.loads(m["data"]))
    await sub.aclose()
    got = (await admin.get(f"/api/runs/{run['id']}")).json()
    return status, gid, run["id"], got, events


async def db_dump() -> str:
    """Todo el texto de todas las tablas (salvo los binarios comprimidos de evidencias)."""
    out = []
    async with get_engine().connect() as conn:
        tables = (
            await conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
            )
        ).scalars()
        for t in list(tables):
            rows = await conn.execute(text(f'SELECT t::text FROM "{t}" t'))  # noqa: S608
            out += [f"{t}: {r}" for r in rows.scalars()]
    return "\n".join(out)


async def redis_dump() -> str:
    out = []
    async for k in app.state.redis.scan_iter():
        if await app.state.redis.type(k) in ("string", b"string"):
            out.append(f"{k}={await app.state.redis.get(k)!r}")
    return "\n".join(out)


async def assert_nowhere(
    admin: Client, gid: str, got: dict[str, Any], events: list[dict[str, Any]], logs: str
) -> None:
    places = {
        "logs y salida": logs,
        "ejecución (API)": json.dumps(got),
        "eventos WebSocket/Redis": json.dumps(events),
        "grafo y procedencia (API)": json.dumps(await state(admin, gid)),
        "base de datos": await db_dump(),
        "redis": await redis_dump(),
    }
    leaks = {
        name: (
            "literal" if any(v in blob for v in SECRETS.values()) else "codificada",
            blob[max(0, i - 60) : i + 40],
        )
        for name, blob in places.items()
        if (i := blob.find(CORE)) >= 0
    }
    assert not leaks, f"la API key aparece en: {leaks}"


def all_logs(caplog: pytest.LogCaptureFixture, capfd: pytest.CaptureFixture[str]) -> str:
    out, err = capfd.readouterr()
    return caplog.text + out + err


@pytest.fixture(autouse=True)
def debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)


# --------------------------------------------------------------------------- excepciones


@pytest.mark.parametrize("tid", ["msg", "cause", "keyerror", "encoded"])
async def test_key_in_exception_never_leaks(
    tid: str,
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    status, gid, _, got, events = await execute(admin, reg, f"advsec.x.{tid}")
    assert status == "error"
    assert got["jobs"][0]["error"], "el error debe registrarse (sin la clave)"
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


# --------------------------------------------------------------------------- log y raw


async def test_key_in_ctx_log_is_redacted_everywhere(
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    status, gid, _, got, events = await execute(admin, reg, "advsec.x.logs")
    assert status == "done"
    assert any(e["type"] == "log" for e in events), "los logs deben llegar (tachados)"
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


async def test_key_in_raw_url_not_in_provenance_nor_evidence(
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    status, gid, _, got, events = await execute(admin, reg, "advsec.x.rawurl")
    assert status == "done"
    st = await state(admin, gid)
    phrase = next(e for e in st["entities"] if e["value"] == "ok-raw")
    assert phrase["provenance"], "debe haber procedencia"
    assert "api.example" in json.dumps(phrase["provenance"])  # la URL se guarda, sin la clave
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


# --------------------------------------------------------------------------- ctx.http


async def test_key_in_http_query_reaches_source_but_not_records(
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    canary: Canary,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    status, gid, _, got, events = await execute(
        admin, reg, "advsec.x.httpq", ("127.0.0.1/32",), settings={"url": canary.url("/v1")}
    )
    assert status == "done", got
    assert len(canary.hits) == 1 and CORE in canary.hits[0]["path"]  # la fuente sí la recibe
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


async def test_key_in_http_status_error_url_never_leaks(
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    canary: Canary,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`raise_for_status()` mete la URL (con la query) en el mensaje de httpx."""
    canary.respond = lambda _p, _h: reply(500, body=b"fallo")
    status, gid, _, got, events = await execute(
        admin, reg, "advsec.x.httpq", ("127.0.0.1/32",), settings={"url": canary.url("/v1")}
    )
    assert status == "error"
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


async def test_key_in_blocked_url_never_leaks(
    admin: Client,
    reg: TransformRegistry,
    stored_key: None,
    caplog: pytest.LogCaptureFixture,
    capfd: pytest.CaptureFixture[str],
) -> None:
    status, gid, _, got, events = await execute(admin, reg, "advsec.x.blocked")
    assert status == "error"
    await assert_nowhere(admin, gid, got, events, all_logs(caplog, capfd))


# --------------------------------------------------------------------------- SSRF de punta a punta


@pytest.mark.parametrize(
    ("allow", "path"),
    [((), "/"), (("10.0.0.0/8",), "/"), (("127.0.0.2/32",), "/"), (("::1/128",), "/")],
)
async def test_transform_ctx_http_cannot_reach_loopback(
    allow: tuple[str, ...], path: str, admin: Client, reg: TransformRegistry, canary: Canary
) -> None:
    status, gid, _, got, _ = await execute(
        admin, reg, "advsec.x.ssrf", allow, settings={"url": canary.url(path)}
    )
    assert status == "error", got
    assert canary.hits == [], f"el transform llegó a 127.0.0.1 con allow={allow}"
    assert "llegó" not in [e["value"] for e in (await state(admin, gid))["entities"]]


async def test_transform_ctx_http_follows_egress_allow(
    admin: Client, reg: TransformRegistry, canary: Canary
) -> None:
    """Control positivo: el `allow` del worker (RASTRO_EGRESS_ALLOW) sí abre el rango."""
    status, _, _, got, _ = await execute(
        admin, reg, "advsec.x.ssrf", ("127.0.0.1/32",), settings={"url": canary.url()}
    )
    assert status == "done", got
    assert len(canary.hits) == 1


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "http://169.254.169.254/latest/meta-data/", "http://[::1]:1/"],
)
async def test_transform_ctx_http_refuses_classic_targets(
    url: str, admin: Client, reg: TransformRegistry
) -> None:
    status, _, _, got, _ = await execute(
        admin, reg, "advsec.x.ssrf", ("127.0.0.1/32",), settings={"url": url}
    )
    assert status == "error", got
