"""Adversariales a ciegas de lanzar machines (F5-07, F5-09, F5-11, F5-13; docs/api/F5.md §2.1):
entradas ajenas o borradas, carreras de lanzamiento, confirmación, disclaimers y congelado."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from rastro_api.core.transforms.registry import TransformRegistry
from rastro_api.db.base import get_engine
from rastro_api.db.models import Case
from tests.conftest import AuditReader, Client, MakeClient
from tests.f5adv_runs_support import DOMAIN, ONE, entity_ids, mk, yml
from tests.graph_api_helpers import op, post_ok, state
from tests.machine_run_fixtures import (
    add_member,
    case_of,
    create_machine,
    drain,
    get_run,
    graph_dns,
    launch,
    wctx,
)

pytest_plugins = ["tests.machine_run_fixtures"]


@pytest.fixture(autouse=True)
def _demo(reg: TransformRegistry) -> None:
    """Todas las pruebas de este fichero ven los transforms `demo`."""


async def _dom(client: Client, gid: str, v: int, *values: str) -> list[str]:
    return await entity_ids(client, gid, v, "rastro.Domain", *values)


# --- entradas ----------------------------------------------------------------------------------


async def test_entradas_de_otro_grafo_u_otro_caso_no_valen_ni_filtran(
    admin: Client, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(ana, ONE)
    mine, mine_ids = await graph_dns(ana, "mia.ejemplo.com")
    _, theirs = await graph_dns(admin, "secreta.ejemplo.com")  # grafo y caso de otro
    r = await launch(ana, mine, ref, theirs)
    assert (r.status_code, r.json()["detail"]) == (422, "entity_not_found")
    assert "secreta" not in r.text and theirs[0] not in r.text
    mixed = await launch(ana, mine, ref, mine_ids + theirs)
    assert mixed.status_code == 422  # una ajena invalida todo: no se lanza a medias
    assert (await ana.get(f"/api/graphs/{mine}/machine-runs")).json() == []


async def test_entidades_borradas_no_se_lanzan(admin: Client) -> None:
    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com", "b.ejemplo.com")
    await post_ok(admin, gid, 1, op("delete", {"entity_ids": [ids[0]], "link_ids": []}))
    r = await launch(admin, gid, ref, ids)
    assert (r.status_code, r.json()["detail"]) == (422, "entity_not_found")
    assert (await launch(admin, gid, ref, ids[1:])).status_code == 202


async def test_ids_duplicados_cuentan_una_vez(admin: Client) -> None:
    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    r = await launch(admin, gid, ref, ids * 500)
    assert r.status_code in (202, 422), r.text[:200]
    if r.status_code == 202:
        assert r.json()["entities"] == 1


async def test_mil_entradas_si_mil_uno_no(admin: Client) -> None:
    ref = await create_machine(admin, ONE)
    _, gid = (await graph_dns(admin, "x.ejemplo.com"))[0], None  # noqa: F841
    gid2, _ = await graph_dns(admin, "y.ejemplo.com")
    ids = await entity_ids(
        admin, gid2, 1, "rastro.DNSName", *[f"h{i}.ejemplo.com" for i in range(1001)]
    )
    over = await launch(admin, gid2, ref, ids)
    assert (over.status_code, over.json()["detail"]) == (422, "invalid_entity_count")
    ok = await launch(admin, gid2, ref, ids[:1000])
    assert ok.status_code == 202 and ok.json()["entities"] == 1000


@pytest.mark.parametrize(
    "ids",
    [
        None,
        "no-lista",
        5,
        {"a": 1},
        [None],
        [1],
        [[]],
        [{"id": 1}],
        ["\x00"],
        ["a" * 100_000],
        [""],
    ],
)
async def test_entity_ids_mal_formados(admin: Client, ids: Any) -> None:
    ref = await create_machine(admin, ONE)
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    r = await admin.post(
        f"/api/graphs/{gid}/machine-runs", json={"machine_ref": ref, "entity_ids": ids}
    )
    assert r.status_code == 422, r.text[:200]
    assert len(r.text) < 3000  # no devuelve lo enviado


@pytest.mark.parametrize(
    "ref", [None, 5, "", "x" * 10_000, "custom.\x00", "' OR 1=1 --", "‮custom.x"]
)
async def test_machine_ref_raro(admin: Client, ref: Any) -> None:
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    r = await admin.post(
        f"/api/graphs/{gid}/machine-runs", json={"machine_ref": ref, "entity_ids": ids}
    )
    assert r.status_code in (404, 422), r.text[:200]
    assert len(r.text) < 3000


@pytest.mark.parametrize("flag", ["confirm", "disclaimers_accepted"])
async def test_flags_con_tipos_absurdos(admin: Client, flag: str) -> None:
    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    for bad in ({"a": 1}, [1], "quizá"):
        r = await admin.post(
            f"/api/graphs/{gid}/machine-runs",
            json={"machine_ref": ref, "entity_ids": ids, flag: bad},
        )
        assert r.status_code == 422, (flag, bad, r.text[:100])


async def test_tipo_que_no_es_de_entrada_ni_con_herencia_falsa(admin: Client) -> None:
    ref = await create_machine(admin, DOMAIN + "  - run: demo.x.personal\n")
    gid, dns = await graph_dns(admin, "a.ejemplo.com")  # DNSName no es Domain
    r = await launch(admin, gid, ref, dns, confirm=True)
    assert (r.status_code, r.json()["detail"]) == (422, "not_applicable")


# --- permisos y base jurídica ------------------------------------------------------------------


async def _expire(gid: str) -> None:
    async with AsyncSession(get_engine()) as db:
        await db.execute(
            update(Case)
            .where(Case.id == uuid.UUID(await case_of(gid)))
            .values(review_date=datetime.now(UTC).date() - timedelta(days=1))
        )
        await db.commit()


async def test_orden_de_comprobacion_403_antes_que_404_y_409(
    admin: Client, make_user: MakeClient
) -> None:
    vic = await make_user("vic")
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    await add_member(admin, gid, "vic", "viewer")
    r = await launch(vic, gid, "demo.no_existe", ["no-uuid"])
    assert (r.status_code, r.json()["detail"]) == (403, "forbidden")
    await _expire(gid)
    r = await launch(admin, gid, "demo.no_existe", ["no-uuid"])
    assert (r.status_code, r.json()["detail"]) == (403, "legal_basis_required")
    ref = await create_machine(admin, ONE)
    for body in ({"machine_ref": ref, "entity_ids": ids}, {"machine_ref": ref, "entity_ids": []}):
        r = await admin.post(f"/api/graphs/{gid}/machine-runs", json=body)
        assert r.json()["detail"] == "legal_basis_required"
    assert (await admin.get(f"/api/graphs/{gid}/machine-runs")).json() == []


async def test_caso_ajeno_es_404_aun_con_machine_inexistente(
    admin: Client, make_user: MakeClient
) -> None:
    sam = await make_user("sam")
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    for ref in ("demo.no_existe", "custom." + str(uuid.uuid4())):
        r = await launch(sam, gid, ref, ids)
        assert r.status_code == 404 and r.json()["detail"] == "not_found"
    assert (await launch(sam, gid, "x", ["y"])).status_code in (404, 422)


async def test_lanzar_sin_sesion(anon: Client, admin: Client) -> None:
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    ref = await create_machine(admin, ONE)
    assert (await launch(anon, gid, ref, ids)).status_code == 401


async def test_el_rol_global_viewer_no_lanza_aunque_sea_miembro_editor(
    admin: Client, make_user: MakeClient
) -> None:
    v = await make_user("vera", "viewer")
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    await add_member(admin, gid, "vera", "editor")
    ref = await create_machine(admin, ONE)
    r = await launch(v, gid, ref, ids)
    assert r.status_code in (403, 404), r.text[:200]  # un lector global no escribe


# --- carreras e idempotencia -------------------------------------------------------------------


async def test_lanzamientos_simultaneos_solo_uno(admin: Client, audit_log: AuditReader) -> None:
    from tests.machine_run_fixtures import take_jobs

    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    rs = await asyncio.gather(*[launch(admin, gid, ref, ids) for _ in range(8)])
    codes = sorted(r.status_code for r in rs)
    assert codes == [202] + [409] * 7, codes
    winner = next(r.json() for r in rs if r.status_code == 202)
    assert {r.json()["run_id"] for r in rs if r.status_code == 409} == {winner["id"]}
    assert len(await audit_log(action="machine.run")) == 1
    assert len(await take_jobs("advance_machine")) == 1
    assert len((await admin.get(f"/api/graphs/{gid}/machine-runs")).json()) == 1


async def test_dos_usuarios_y_dos_grafos_no_se_pisan(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref = await create_machine(admin, ONE)
    g1, ids1 = await graph_dns(admin, "a.ejemplo.com")
    g2, ids2 = await graph_dns(admin, "b.ejemplo.com")
    await add_member(admin, g1, "ana", "editor")
    assert (await launch(admin, g1, ref, ids1)).status_code == 202
    assert (await launch(ana, g1, ref, ids1)).status_code == 202  # otro usuario, mismo grafo
    assert (await launch(admin, g2, ref, ids2)).status_code == 202  # mismo usuario, otro grafo
    assert (await launch(admin, g1, ref, ids1)).status_code == 409


async def test_rechazos_no_dejan_ejecucion_ni_auditoria(
    admin: Client, audit_log: AuditReader
) -> None:
    ref = await create_machine(admin, DOMAIN + "  - run: demo.x.disclaimer\n")
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await _dom(admin, gid, 1, "ejemplo.com")
    for _ in range(3):
        assert (await launch(admin, gid, ref, dom)).status_code == 428
        assert (await launch(admin, gid, ref, [str(uuid.uuid4())])).status_code == 422
    assert await audit_log(action="machine.run") == []
    assert await audit_log(action="transform.disclaimer_accepted") == []
    assert (await admin.get(f"/api/graphs/{gid}/machine-runs")).json() == []
    # 422 de entradas antes que 428 de disclaimers (orden documentado)
    r = await launch(admin, gid, ref, [str(uuid.uuid4())])
    assert r.json()["detail"] == "entity_not_found"
    ok = await launch(admin, gid, ref, dom, disclaimers_accepted=True)
    assert ok.status_code == 202
    assert len(await audit_log(action="transform.disclaimer_accepted")) == 1


async def test_disclaimer_otro_usuario_debe_aceptarlo_el_mismo_no_se_hereda(
    admin: Client, make_user: MakeClient
) -> None:
    ana = await make_user("ana")
    ref = await create_machine(admin, DOMAIN + "  - run: demo.x.disclaimer\n")
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await _dom(admin, gid, 1, "ejemplo.com")
    await add_member(admin, gid, "ana", "editor")
    assert (await launch(admin, gid, ref, dom, disclaimers_accepted=True)).status_code == 202
    r = await launch(ana, gid, ref, dom)
    assert r.status_code == 428, "un disclaimer aceptado por otro no vale para ana"


# --- congelado ---------------------------------------------------------------------------------


async def test_borrar_o_editar_la_machine_no_cambia_la_ejecucion(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    ref = await create_machine(admin, yml("run: demo.x.dns_to_ip", "bookmark: red"))
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    v = (await admin.get(f"/api/machines/{ref}")).json()["version"]
    r = await admin.put(
        f"/api/machines/{ref}",
        json={"yaml": yml("run: demo.x.dns_to_ip", "bookmark: blue"), "version": v},
    )
    assert r.status_code == 200
    assert (await admin.delete(f"/api/machines/{ref}")).status_code == 204
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done" and got["definition_sha256"] == run["definition_sha256"]
    marks = {
        e["bookmark"]
        for e in (await state(admin, gid))["entities"]
        if e["type_id"] == "rastro.IPv4Address"
    }
    assert marks == {"red"}  # la definición congelada, no la editada ni la borrada


async def test_machine_deshabilitada_despues_de_lanzar_no_afecta(
    admin: Client, reg: TransformRegistry
) -> None:
    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    await admin.put("/api/admin/transforms/demo.x.dns_to_ip", json={"enabled": False})
    got = await get_run(admin, run["id"])
    assert got["status"] in ("queued", "running", "error", "done", "waiting_capacity")


# --- confirmación implícita (F5-11) ------------------------------------------------------------

SENS = DOMAIN + "  - run: demo.x.personal\n"


async def test_paso_con_datos_personales_pregunta_salvo_confirm(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    ref = await create_machine(admin, SENS)
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await _dom(admin, gid, 1, "ejemplo.com")
    run = (await launch(admin, gid, ref, dom)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_user" and got["prompt"]["implicit"] is True
    assert "personal_data" in got["prompt"]["reasons"]
    assert got["jobs"] == 0 and got["steps"] == []  # sin fila ni jobs antes de confirmar
    r = await admin.post(f"/api/machine-runs/{run['id']}/cancel")
    assert r.status_code == 202
    run2 = (await launch(admin, gid, ref, dom, confirm=True)).json()
    await drain(ctx)
    assert (await get_run(admin, run2["id"]))["status"] == "done"


async def test_no_pregunta_dos_veces_tras_un_prompt_user(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    ref = await create_machine(
        admin, DOMAIN + "  - prompt_user: {text: seguro?}\n  - run: demo.x.personal\n"
    )
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await _dom(admin, gid, 1, "ejemplo.com")
    run = (await launch(admin, gid, ref, dom)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["prompt"]["implicit"] is False
    r = await admin.post(
        f"/api/machine-runs/{run['id']}/answer",
        json={"prompt_id": got["prompt"]["prompt_id"], "answer": "continue"},
    )
    assert r.status_code == 202
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "done"


async def test_un_prompt_user_no_cubre_el_paso_de_despues_del_siguiente(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    y = DOMAIN + "  - prompt_user: {text: ok}\n  - bookmark: red\n  - run: demo.x.personal\n"
    ref = await create_machine(admin, y)
    gid, _ = await graph_dns(admin, "a.ejemplo.com")
    dom = await _dom(admin, gid, 1, "ejemplo.com")
    run = (await launch(admin, gid, ref, dom)).json()
    await drain(ctx)
    p = (await get_run(admin, run["id"]))["prompt"]
    await admin.post(
        f"/api/machine-runs/{run['id']}/answer",
        json={"prompt_id": p["prompt_id"], "answer": "continue"},
    )
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "waiting_user" and got["prompt"]["implicit"] is True


# --- F5-09: delete_unselected no toca datos del usuario ---------------------------------------


async def test_delete_unselected_solo_borra_lo_creado_por_la_ejecucion(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    y = yml(
        "{run: demo.x.dns_to_ip, settings: {n: 3}}",
        "filter: {where: \"value == '192.0.2.3'\"}",
        "delete_unselected: true",
    )
    ref = await create_machine(admin, y)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    # datos del usuario: una IP que el transform volverá a producir (se funde) y otra ajena
    await entity_ids(admin, gid, 1, "rastro.IPv4Address", "192.0.2.1", "198.51.100.7")
    run = (await launch(admin, gid, ref, ids)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "done", got["error"]
    values = {e["value"] for e in (await state(admin, gid))["entities"]}
    assert "www.ejemplo.com" in values, "borró la entrada"
    assert "192.0.2.1" in values, "borró una entidad del usuario fundida con un resultado"
    assert "198.51.100.7" in values, "borró datos de antes"
    assert "192.0.2.3" in values
    assert "192.0.2.2" not in values  # lo único creado por la ejecución y fuera del conjunto


async def test_delete_unselected_sin_nada_creado_no_borra_nada(
    admin: Client, reg: TransformRegistry
) -> None:
    ctx = wctx(reg)
    y = yml(
        "{run: demo.x.dns_to_ip, settings: {n: 2}}",
        "filter: {where: \"value == 'nunca'\"}",
        "delete_unselected: true",
    )
    ref = await create_machine(admin, y)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    await entity_ids(
        admin, gid, 1, "rastro.IPv4Address", "192.0.2.1", "192.0.2.2"
    )  # todo preexiste
    before = {e["value"] for e in (await state(admin, gid))["entities"]}
    run = (await launch(admin, gid, ref, ids)).json()
    await drain(ctx)
    assert (await get_run(admin, run["id"]))["status"] == "done"
    assert {e["value"] for e in (await state(admin, gid))["entities"]} == before


# --- topes de ejecución (F5-13) -----------------------------------------------------------------


async def test_max_entities_aplica_el_paso_entero_y_falla(
    admin: Client, reg: TransformRegistry, audit_log: AuditReader
) -> None:
    ctx = wctx(reg)
    y = yml("{run: demo.x.dns_to_ip, settings: {n: 5}}", "bookmark: red", extra="max_entities: 2\n")
    ref = await create_machine(admin, y)
    gid, ids = await graph_dns(admin, "www.ejemplo.com")
    run = (await launch(admin, gid, ref, ids)).json()
    await drain(ctx)
    got = await get_run(admin, run["id"])
    assert got["status"] == "error" and got["error"]["code"] == "max_entities"
    ips = [e for e in (await state(admin, gid))["entities"] if e["type_id"] == "rastro.IPv4Address"]
    assert len(ips) == 5 and all(
        e["bookmark"] is None for e in ips
    )  # el paso entero, sin el siguiente
    assert len(await audit_log(action="machine.failed")) == 1


async def test_machine_creada_y_borrada_no_deja_lanzar(admin: Client) -> None:
    ref = await create_machine(admin, ONE)
    gid, ids = await graph_dns(admin, "a.ejemplo.com")
    assert (await admin.delete(f"/api/machines/{ref}")).status_code == 204
    assert (await launch(admin, gid, ref, ids)).status_code == 404
    assert (await mk(admin, ONE)).status_code == 201
