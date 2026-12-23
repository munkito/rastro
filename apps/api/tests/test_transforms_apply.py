"""Aplicar la salida de un transform: fusión, enlaces, procedencia y evidencias (F2-09)."""

import gzip
import hashlib
import math
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.apply import RawResponse, RunInfo, apply_results, fan_positions
from rastro_api.db.base import get_engine
from rastro_api.db.graph_models import Provenance
from rastro_api.db.transform_models import Evidence
from rastro_api.main import app
from rastro_sdk import OutEntity, spec_of, transform
from tests.conftest import Client
from tests.graph_api_helpers import add, id_map, new_graph, post_ok, state


@transform(
    id="core.demo.domain_to_ip",
    active=False,
    input="rastro.Domain",
    outputs=["rastro.IPv4Address"],
    version="1.2.3",
    source="DNS de prueba",
)
async def demo(entity: Any, ctx: Any) -> list[OutEntity]:
    return []


SPEC = spec_of(demo)
BODY = b'{"answer":["192.0.2.1"]}'
RAW = RawResponse(hashlib.sha256(BODY).hexdigest(), "https://dns.example/q", None)


async def setup(admin: Client) -> tuple[str, str, dict[str, Any]]:
    _, gid = await new_graph(admin)
    res = await post_ok(admin, gid, 0, add("ejemplo.com"))
    st = await state(admin, gid)
    ent = next(
        e for e in st["entities"] if e["id"] == next(iter(id_map(res["results"][0]).values()))
    )
    return gid, ent["id"], ent


def info(gid: str) -> RunInfo:
    return RunInfo(uuid.uuid4(), uuid.uuid4(), uuid.UUID(gid), "root", {"resolver": "1.1.1.1"})


async def apply(i: RunInfo, ent: dict[str, Any], results: list[OutEntity], raws=(RAW,)):  # type: ignore[no-untyped-def]
    async with AsyncSession(get_engine(), expire_on_commit=False) as db:
        out = await apply_results(
            db,
            spec=SPEC,
            info=i,
            input_entity=ent,
            results=results,
            raws=list(raws),
            catalog=app.state.catalog,
        )
        await db.commit()
        return out


def test_posiciones_en_anillos() -> None:
    pos = fan_positions(100, 50, 13)
    assert len(pos) == 13
    first = [p for p in pos if abs(math.dist(p, (100, 50)) - 220) < 1e-6]
    assert len(first) == 8  # los huecos cuya etiqueta pisaría la de otro se saltan
    assert all(abs(math.dist(p, (100, 50)) - 380) < 1e-6 for p in pos if p not in first)


def test_las_etiquetas_de_los_resultados_no_se_pisan() -> None:
    """F6b-2: la etiqueta va a la derecha; dos resultados casi a la misma altura no la comparten."""
    from rastro_api.core.transforms.apply import LABEL_BAND, LABEL_WIDTH

    for n in (3, 12, 40):
        pos = fan_positions(0, 0, n, occupied=[(0.0, 0.0)])
        for i, p in enumerate(pos):
            for q in pos[i + 1 :]:
                assert abs(p[1] - q[1]) >= LABEL_BAND or abs(p[0] - q[0]) >= LABEL_WIDTH, (n, p, q)


def test_las_posiciones_esquivan_lo_que_ya_hay() -> None:
    """Un resultado nunca cae encima de una entidad existente ni de otro resultado."""
    taken = [(100.0, 50.0 + 220.0), (100.0 + 220.0, 50.0)]  # debajo y a la derecha de la entrada
    pos = fan_positions(100, 50, 2, occupied=taken)
    for p in pos:
        assert all(math.dist(p, t) >= 110 for t in taken)
    assert math.dist(pos[0], pos[1]) >= 110
    # lleno el primer anillo: pasa al siguiente
    ring = fan_positions(100, 50, 8)
    out = fan_positions(100, 50, 1, occupied=ring)
    assert abs(math.dist(out[0], (100, 50)) - 380) < 1e-6


async def test_crea_entidades_enlaces_y_procedencia(admin: Client) -> None:
    gid, eid, ent = await setup(admin)
    i = info(gid)
    out = await apply(
        i,
        ent,
        [
            OutEntity("rastro.IPv4Address", "192.0.2.1", link_label="A"),
            OutEntity("rastro.IPv4Address", "192.0.2.2", link_label="A"),
        ],
    )
    assert out is not None and len(out.entity_ids) == 2
    assert [c["author"] for c in out.committed] == ["transform:core.demo.domain_to_ip@1.2.3"] * 2
    st = await state(admin, gid)
    ips = [e for e in st["entities"] if e["type_id"] == "rastro.IPv4Address"]
    assert sorted(e["value"] for e in ips) == ["192.0.2.1", "192.0.2.2"]
    p = ips[0]["provenance"][0]
    assert p["transform_id"] == "core.demo.domain_to_ip" and p["transform_version"] == "1.2.3"
    assert p["raw_response_sha256"] == hashlib.sha256(BODY).hexdigest()
    assert p["input_entity_id"] == eid and p["run_id"] == str(i.run_id)
    assert p["parameters"] == {"resolver": "1.1.1.1"} and p["raw_response_ref"] is None
    links = [lk for lk in st["links"] if lk["source_id"] == eid]
    assert len(links) == 2 and all(lk["label"] == "A" and not lk["manual"] for lk in links)
    async with AsyncSession(get_engine()) as db:
        n = await db.scalar(
            select(func.count())
            .select_from(Provenance)
            .where(Provenance.graph_id == uuid.UUID(gid))
        )
    assert n == 4


async def test_repetir_el_mismo_job_no_duplica(admin: Client) -> None:
    gid, _, ent = await setup(admin)
    i = info(gid)
    res = [OutEntity("rastro.IPv4Address", "192.0.2.1")]
    first = await apply(i, ent, res)
    again = await apply(i, ent, res)
    assert first is not None and again is not None
    assert again.outcome.applied == 0
    assert len((await state(admin, gid))["entities"]) == 2


async def test_se_funde_con_lo_que_ya_habia(admin: Client) -> None:
    gid, _, ent = await setup(admin)
    out = await apply(info(gid), ent, [OutEntity("rastro.Domain", "EJEMPLO.com.")])
    assert out is not None
    st = await state(admin, gid)
    assert len(st["entities"]) == 1  # el resultado es la propia entrada: se funde
    assert st["entities"][0]["provenance"][0]["transform_id"] == "core.demo.domain_to_ip"


async def test_enriquecer_la_entrada_suma_propiedades_sin_enlace_ni_moverla(admin: Client) -> None:
    """F6: un resultado con el tipo y el valor de la entrada se aplica como propiedades de ella."""
    gid, eid, ent = await setup(admin)
    props = {"country": "ES", "line_type": "mobile"}
    out = await apply(
        info(gid),
        ent,
        [
            OutEntity("rastro.Domain", "ejemplo.com", properties=props),
            OutEntity("rastro.IPv4Address", "192.0.2.1"),
        ],
    )
    assert out is not None
    st = await state(admin, gid)
    me = next(e for e in st["entities"] if e["id"] == eid)
    assert {k: me["properties"].get(k) for k in props} == props
    assert (me["x"], me["y"]) == (ent["x"], ent["y"])
    assert all(lk["target_id"] != eid for lk in st["links"])  # nunca se enlaza consigo misma
    assert len(st["links"]) == 1
    assert {p["transform_id"] for p in me["provenance"]} == {"core.demo.domain_to_ip"}


async def test_sin_resultados_no_hace_nada(admin: Client) -> None:
    gid, _, ent = await setup(admin)
    assert await apply(info(gid), ent, []) is None


async def test_con_evidencias_guarda_la_respuesta_y_su_hash_coincide(admin: Client) -> None:
    gid, _, ent = await setup(admin)
    raw = RawResponse(RAW.sha256, RAW.url, BODY)
    await apply(info(gid), ent, [OutEntity("rastro.IPv4Address", "192.0.2.9")], raws=[raw])
    st = await state(admin, gid)
    p = next(e for e in st["entities"] if e["value"] == "192.0.2.9")["provenance"][0]
    async with AsyncSession(get_engine()) as db:
        ev = await db.scalar(select(Evidence).where(Evidence.graph_id == uuid.UUID(gid)))
    assert ev is not None and p["raw_response_ref"] == f"evidence:{ev.id}"
    assert hashlib.sha256(gzip.decompress(ev.body_gz)).hexdigest() == p["raw_response_sha256"]
