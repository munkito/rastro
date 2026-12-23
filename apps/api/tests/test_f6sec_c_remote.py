"""F6 (auditoría): respuestas de servidores TRX y rastro-remote acotadas (F44, F45)."""

import threading
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.transforms import remote_run, trx_run, trx_xml
from rastro_api.core.transforms.trx_xml import TrxError, parse_response
from rastro_api.main import app
from rastro_worker.execute import run_transform
from tests.conftest import Client
from tests.remote_fixtures import server_with_manifest
from tests.test_remote_run import RUN_URL, ctx, job_of, launch


def test_f6sec_f44_trx_con_demasiados_elementos_se_rechaza_antes_de_parsear(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(trx_xml, "MAX_XML_TAGS", 100)
    body = b"<MaltegoMessage>" + b"<a/>" * 200 + b"</MaltegoMessage>"
    with pytest.raises(TrxError, match="demasiados elementos"):
        parse_response(body)

    def boom(*_a: Any, **_k: Any) -> Any:
        raise AssertionError("no debe parsearse")

    monkeypatch.setattr(trx_xml.SafeET, "fromstring", boom)
    with pytest.raises(TrxError, match="demasiados elementos"):
        parse_response(body)


def test_f6sec_f44_una_respuesta_normal_cabe_en_el_tope() -> None:
    # 10.000 entidades con unos pocos campos: el máximo legítimo
    entity = (
        b'<Entity Type="maltego.Domain"><Value>a.com</Value><Weight>1</Weight>'
        b'<AdditionalFields><Field Name="x">1</Field><Field Name="y">2</Field>'
        b"</AdditionalFields></Entity>"
    )
    body = (
        b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
        + entity * 10_000
        + b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
    )
    assert len(body) < trx_xml.MAX_RESPONSE_BYTES
    assert len(parse_response(body).entities) == trx_xml.MAX_ENTITIES


async def test_f6sec_f44_el_runner_trx_parsea_fuera_del_bucle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[int] = []
    real = trx_run.parse_response

    def spy(body: bytes) -> Any:
        seen.append(threading.get_ident())
        return real(body)

    monkeypatch.setattr(trx_run, "parse_response", spy)
    runner = trx_run.make_trx_runner(
        base_url="https://trx.example/",
        trx_name="x",
        outputs=(),
        catalog={},
        ready=True,
        token=None,
    )
    from rastro_sdk import InEntity

    class Http:
        async def post(self, *_a: Any, **_k: Any) -> httpx.Response:
            return httpx.Response(
                200,
                content=b"<MaltegoMessage><MaltegoTransformResponseMessage/></MaltegoMessage>",
            )

    class Ctx:
        settings: dict[str, Any] = {}  # noqa: RUF012
        limit = 12
        http = Http()

        def raw(self, *_a: Any) -> None: ...
        def log(self, *_a: Any) -> None: ...

    await runner(InEntity("maltego.Domain", "a.com", {}, "1"), Ctx())
    assert seen and seen[0] != threading.get_ident()


async def test_f6sec_f45_remote_recorta_las_entidades_antes_de_validar(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    await server_with_manifest(admin)
    monkeypatch.setattr(remote_run, "MAX_ENTITIES", 5)
    _, _, run = await launch(admin)
    calls: list[Any] = []
    real = remote_run.validate_entity

    def spy(raw: Any, allowed: Any) -> Any:
        calls.append(raw)
        return real(raw, allowed)

    monkeypatch.setattr(remote_run, "validate_entity", spy)
    with respx.mock() as mock:
        mock.post(RUN_URL).mock(return_value=httpx.Response(200, json={"entities": [0] * 1000}))
        assert await run_transform(ctx(), run["jobs"][0]["id"]) == "done"
    assert len(calls) == 5
    assert (await job_of(admin, run))["status"] == "done"


# --- F14 y F27: el reparto de posiciones no es cuadrático ---------------------------------


def _reference(
    x: float, y: float, n: int, occupied: list[tuple[float, float]]
) -> list[tuple[float, float]]:
    """La versión original (cuadrática): el resultado de la nueva debe ser idéntico."""
    import math

    from rastro_api.core.transforms.apply import (
        LABEL_BAND,
        LABEL_WIDTH,
        MIN_GAP,
        RADIUS,
        RING,
        RING_STEP,
    )

    def clear(p: tuple[float, float], t: tuple[float, float]) -> bool:
        if abs(p[1] - t[1]) < LABEL_BAND and abs(p[0] - t[0]) < LABEL_WIDTH:
            return False
        return math.dist(p, t) >= MIN_GAP

    taken, out, ring = list(occupied), [], 0
    while len(out) < n:
        count = RING if taken else min(RING, n - len(out))
        r = RADIUS + ring * RING_STEP
        for k in range(count):
            if len(out) == n:
                break
            a = 2 * math.pi * k / count - math.pi / 2
            p = (x + r * math.cos(a), y + r * math.sin(a))
            if all(clear(p, t) for t in taken):
                out.append(p)
                taken.append(p)
        ring += 1
    return out


def test_f6sec_f14_fan_positions_igual_que_la_version_cuadratica() -> None:
    import random

    from rastro_api.core.transforms.apply import fan_positions

    rnd = random.Random(7)  # noqa: S311
    for n, m in ((1, 0), (13, 0), (40, 30), (60, 200)):
        occ = [(rnd.uniform(-600, 600), rnd.uniform(-600, 600)) for _ in range(m)]
        assert fan_positions(5.0, -3.0, n, occ) == _reference(5.0, -3.0, n, occ)


def test_f6sec_f14_fan_positions_hace_trabajo_casi_lineal(monkeypatch: pytest.MonkeyPatch) -> None:
    import math

    from rastro_api.core.transforms import apply

    calls = 0
    real = math.dist

    def counting(a: Any, b: Any) -> float:
        nonlocal calls
        calls += 1
        return real(a, b)

    monkeypatch.setattr(apply.math, "dist", counting)
    occ = [(float(i % 100) * 40, float(i // 100) * 40) for i in range(2000)]
    out = apply.fan_positions(2000.0, 400.0, 1500, occ)
    assert len(out) == 1500
    # la versión cuadrática hacía más de 1,5 millones de comprobaciones
    assert calls < 300_000, calls


async def test_f6sec_f27_apply_acota_las_entidades_cercanas_y_calcula_fuera_del_bucle(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from sqlalchemy.ext.asyncio import AsyncSession

    from rastro_api.core.transforms import apply
    from rastro_api.db.base import get_engine
    from rastro_sdk import OutEntity
    from tests.graph_api_helpers import add, post_ok
    from tests.test_transforms_apply import SPEC, info, setup

    gid, _, ent = await setup(admin)
    for i in range(8):
        await post_ok(admin, gid, i + 1, add(f"v{i}.example.com"))
    seen: dict[str, Any] = {}
    real = apply.fan_positions

    def spy(x: float, y: float, n: int, occupied: Any = ()) -> Any:
        seen["thread"], seen["occupied"] = threading.get_ident(), len(list(occupied))
        return real(x, y, n, occupied)

    monkeypatch.setattr(apply, "fan_positions", spy)
    monkeypatch.setattr(apply, "MAX_NEAR_ENTITIES", 3)
    raw = apply.RawResponse(hashlib.sha256(b"x").hexdigest(), "https://x.example/", None)
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        await apply.apply_results(
            db,
            spec=SPEC,
            info=info(gid),
            input_entity=ent,
            results=[OutEntity("rastro.IPv4Address", "192.0.2.9")],
            raws=[raw],
            catalog=app.state.catalog,
        )
    assert seen["occupied"] == 3
    assert seen["thread"] != threading.get_ident()
