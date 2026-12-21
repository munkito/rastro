"""Adversariales F5 · E6: cron, zona horaria, cambio de hora y tope de programaciones (F5-18). Caja
negra: el reloj se inyecta en el barrido (`Clock`) y `next_run_at` se fija en la BD."""
# ruff: noqa: E501, B007

import asyncio
import itertools
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from tests.conftest import Client, MakeClient
from tests.f5adv_sched_support import ctx_for, cycle, mk_sched, runs_of, set_sched
from tests.machine_run_fixtures import add_member, create_machine, graph_dns
from tests.schedule_fixtures import WATCH_MACHINE, Clock, Watch, schedule_body, watch

__all__ = ["watch"]
MADRID = ZoneInfo("Europe/Madrid")


async def _setup(client: Client) -> tuple[str, str, list[str]]:
    ref = await create_machine(client, WATCH_MACHINE)
    gid, ids = await graph_dns(client, "www.ejemplo.com")
    return ref, gid, ids


async def _post(c: Client, gid: str, ref: str, ids: list[str], **over: object) -> object:
    return await asyncio.wait_for(
        c.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, **over)), 20
    )


BAD_CRON = [
    "* * * * *", "*/5 * * * *", "0,30 * * * *", "0-5 * * * *", "60 * * * *", "-1 * * * *",
    "1.5 * * * *", "0 24 * * *", "0 * 0 * *", "0 * 32 * *", "0 * * 0 *", "0 * * 13 *",
    "0 * * * 8", "0 * * * * *", "0 * * *", "", "   ", "@hourly", "@daily", "0 */0 * * *",
    "0 1-5/0 * * *", "0 99999999999999999999 * * *", "0 * * * MON-FOO", "x * * * *",
    "0 a * * *", "0 , * * *", "0 1,,2 * * *", "0 - * * *", "0 /2 * * *", "0 */ * * *",
    "0 * * * *;rm -rf /", "0 * * * * # c", "$(id) * * * *", "0 * * * *\n* * * * *",
    "0\x00 * * * *", "0 * * * ?", "0 * * L *", "0 * * * 1#2", "0 * W * *",
]  # fmt: skip


@pytest.mark.parametrize("cron", BAD_CRON)
async def test_cron_invalido_es_422_nunca_500(
    watch: Watch, make_user: MakeClient, cron: str
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, cron=cron)
    assert r.status_code == 422, (cron, r.text)  # type: ignore[attr-defined]
    assert (await ana.get(f"/api/graphs/{gid}/schedules")).json() == []


async def test_el_minuto_debe_ser_un_numero_fijo(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    for cron in ("* * * * *", "*/15 * * * *", "0,30 * * * *", "10-20 * * * *", "0-59/5 * * * *"):
        r = await _post(ana, gid, ref, ids, cron=cron)
        assert r.status_code == 422 and r.json()["detail"] == "cron_invalid", cron  # type: ignore[attr-defined]
        assert r.json()["problem"]["code"] and r.json()["problem"]["message"], cron  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "cron",
    ["0 * * * *", "59 23 * * *", "0 */2 * * *", "15 9-17 * * 1-5", "30 6,18 * * 0,6",
     "0 0 1,15 * *", "0 8 * 1-6 *", "5 0-23/6 * * *", "0 12 * * 7"],
)  # fmt: skip
async def test_cron_valido_se_acepta_y_calcula_proximas(
    watch: Watch, make_user: MakeClient, cron: str
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, cron=cron, tz="UTC")
    assert r.status_code == 201, (cron, r.text)  # type: ignore[attr-defined]
    s = r.json()  # type: ignore[attr-defined]
    runs = [datetime.fromisoformat(x) for x in s["next_runs"]]
    assert len(runs) == 3 and runs == sorted(set(runs)) and runs[0] > datetime.now(UTC)
    assert all(b - a >= timedelta(hours=1) for a, b in itertools.pairwise(runs))
    minute = int(cron.split()[0])
    assert all(t.minute == minute and t.second == 0 for t in runs)


async def test_proximas_en_la_hora_local_de_la_zona(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    for tz in ("Europe/Madrid", "America/New_York", "Asia/Tokyo", "UTC", "Pacific/Auckland"):
        r = await _post(ana, gid, ref, ids, cron="15 9-17/4 * * 1-5", tz=tz)
        assert r.status_code == 201, (tz, r.text)  # type: ignore[attr-defined]
        for raw in r.json()["next_runs"]:  # type: ignore[attr-defined]
            loc = datetime.fromisoformat(raw).astimezone(ZoneInfo(tz))
            assert (loc.minute, loc.hour in (9, 13, 17), loc.isoweekday() <= 5) == (15, True, True)


async def test_zona_con_media_hora(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, cron="0 12 * * *", tz="Asia/Kolkata")
    assert r.status_code == 201  # type: ignore[attr-defined]
    for raw in r.json()["next_runs"]:  # type: ignore[attr-defined]
        assert datetime.fromisoformat(raw).astimezone(UTC).strftime("%H:%M") == "06:30"


@pytest.mark.parametrize(
    "tz",
    ["Marte/Olimpo", "../../etc/passwd", " UTC", "UTC ", "Europe/Madrid\x00", "europe/madrid ",
     "+02:00", "UTC+2", "GMT+25", "x" * 65, "Europe/" + "a" * 70, "'; DROP TABLE users;--",
     "Europe\\Madrid", "Europe//Madrid", "/etc/localtime", "..", ".", "Europe", "América/Madrid"],
)  # fmt: skip
async def test_zona_invalida(watch: Watch, make_user: MakeClient, tz: str) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, tz=tz)
    assert r.status_code == 422, (tz, r.text)  # type: ignore[attr-defined]
    assert (await ana.get(f"/api/graphs/{gid}/schedules")).json() == []


async def test_tz_por_defecto_utc_y_nulos(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    body = schedule_body(ref, ids)
    body.pop("tz")
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=body)
    assert r.status_code == 201 and r.json()["tz"] == "UTC"
    for bad in ({"cron": None}, {"cron": 5}, {"cron": ["0 * * * *"]}, {"tz": 5}, {"tz": None},
                {"entity_ids": None}, {"entity_ids": "x"}, {"enabled": "quizás"}):  # fmt: skip
        r = await ana.post(f"/api/graphs/{gid}/schedules", json={**body, **bad})
        assert r.status_code in (201, 422), (bad, r.text)
        if r.status_code == 201:  # null puede significar «por defecto»; nunca algo inválido
            assert r.json()["cron"] == "0 * * * *" or bad.get("cron") is None


@pytest.mark.xfail(
    strict=True,
    reason="HALLAZGO: un cron de 65-100 caracteres (válido según F5.md §5) revienta al insertar: "
    "machine_schedules.cron es VARCHAR(64) y la API acepta hasta 100",
)
async def test_largo_maximo_de_cron_y_zona(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    cron = "0 " + ",".join(str(h) for h in range(24)) + " * * *"  # válido, más de 64 caracteres
    assert 64 < len(cron) <= 100
    r = await _post(ana, gid, ref, ids, cron=cron)
    assert r.status_code == 201, r.text  # type: ignore[attr-defined]
    assert r.json()["cron"] == cron  # type: ignore[attr-defined]
    r = await _post(ana, gid, ref, ids, cron="0 " + ",".join(["1"] * 60) + " * * *")
    assert r.status_code == 422  # > 100 caracteres


@pytest.mark.parametrize(
    "cron", ["0 0 31 2 *", "0 0 30 2 *", "0 0 31 4,6,9,11 *", "0 0 29 2 1", "0 0 30-31 2 *"]
)
async def test_cron_que_nunca_o_casi_nunca_dispara_no_cuelga(
    watch: Watch, make_user: MakeClient, cron: str
) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, cron=cron)  # falla con TimeoutError si se cuelga
    assert r.status_code in (201, 422), (cron, r.text)  # type: ignore[attr-defined]
    if r.status_code == 201:  # type: ignore[attr-defined]
        s = r.json()  # type: ignore[attr-defined]
        assert all(datetime.fromisoformat(x) > datetime.now(UTC) for x in s["next_runs"])
        assert (await ana.get(f"/api/schedules/{s['id']}")).status_code == 200


async def test_cron_largo_de_29_febrero(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    r = await _post(ana, gid, ref, ids, cron="0 0 29 2 *", tz="UTC")
    assert r.status_code == 201  # type: ignore[attr-defined]
    for raw in r.json()["next_runs"]:  # type: ignore[attr-defined]
        t = datetime.fromisoformat(raw)
        assert (t.month, t.day) == (2, 29)


async def _fires(
    w: Watch, sid: str, tz: str, cron: str, start: datetime, end: datetime
) -> list[datetime]:
    """Barre el reloj de media en media hora y devuelve cuándo se creó una ejecución nueva."""
    await set_sched(sid, next_run_at=start - timedelta(hours=1))
    clock = Clock(start)
    ctx = ctx_for(w, clock)
    w.set("192.0.2.1")
    seen = 0
    out: list[datetime] = []
    while clock() <= end:
        await cycle(ctx)
        n = len(await runs_of(sid))
        if n > seen:
            out.append(clock())
            seen = n
        clock.advance(minutes=30)
    return out


async def test_cambio_de_hora_primavera_salta_la_hora_inexistente(
    watch: Watch, make_user: MakeClient
) -> None:
    """2027-03-28 en Madrid: de las 02:00 se pasa a las 03:00; las 02:30 no existen."""
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids, cron="30 2 * * *", tz="Europe/Madrid")
    start = datetime(2027, 3, 27, 12, 0, tzinfo=UTC)
    fires = await _fires(
        watch, s["id"], "Europe/Madrid", "30 2 * * *", start, start + timedelta(hours=40)
    )
    # una de recuperación al empezar (había vencido) y ninguna el día del cambio
    assert fires[0] == start
    assert [f for f in fires[1:] if f.date() == datetime(2027, 3, 28).date()] == []
    local = [f.astimezone(MADRID).strftime("%d %H:%M") for f in fires[1:]]
    assert local == ["29 02:30"], local


async def test_cambio_de_hora_otono_ejecuta_una_sola_vez(
    watch: Watch, make_user: MakeClient
) -> None:
    """2027-10-31 en Madrid: de las 03:00 se vuelve a las 02:00; las 02:30 ocurren dos veces."""
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids, cron="30 2 * * *", tz="Europe/Madrid")
    start = datetime(2027, 10, 30, 12, 0, tzinfo=UTC)
    fires = await _fires(
        watch, s["id"], "Europe/Madrid", "30 2 * * *", start, start + timedelta(hours=40)
    )
    day = [f for f in fires[1:] if f.date() == datetime(2027, 10, 31).date()]
    assert len(day) == 1, fires
    assert [f.astimezone(MADRID).strftime("%d") for f in fires[1:]] == ["31", "01"], fires


async def test_hora_que_cae_en_el_hueco_con_cron_horario(
    watch: Watch, make_user: MakeClient
) -> None:
    """Un cron horario no pierde ni duplica horas fuera del hueco: 24 - 1 disparos en el día corto."""
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    s = await mk_sched(ana, gid, ref, ids, cron="0 * * * *", tz="Europe/Madrid")
    start = datetime(2027, 3, 27, 23, 0, tzinfo=UTC)  # 00:00 del 28 en Madrid
    fires = await _fires(
        watch, s["id"], "Europe/Madrid", "0 * * * *", start, start + timedelta(hours=23, minutes=30)
    )
    locals_ = [f.astimezone(MADRID).strftime("%H") for f in fires[1:]]
    assert "02" not in locals_ and len(locals_) == len(set(locals_)), locals_
    assert len(locals_) in (22, 23)


async def test_tope_de_100_programaciones_por_grafo(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    for i in range(100):
        r = await ana.post(
            f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, cron=f"{i % 60} * * * *")
        )
        assert r.status_code == 201, (i, r.text)
    r = await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    assert (r.status_code, r.json()["detail"]) == (409, "quota_exceeded")
    # otro grafo del mismo usuario no está limitado por este
    ref2, gid2, ids2 = await _setup(ana)
    assert (
        await ana.post(f"/api/graphs/{gid2}/schedules", json=schedule_body(ref2, ids2))
    ).status_code == 201
    # borrar una libera sitio
    first = (await ana.get(f"/api/graphs/{gid}/schedules")).json()[0]["id"]
    assert (await ana.delete(f"/api/schedules/{first}")).status_code == 204
    assert (
        await ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
    ).status_code == 201


async def test_el_tope_aguanta_la_concurrencia(watch: Watch, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    ref, gid, ids = await _setup(ana)
    for i in range(98):
        r = await ana.post(
            f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids, enabled=False)
        )
        assert r.status_code == 201
    rs = await asyncio.gather(
        *[ana.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids)) for _ in range(8)]
    )
    ok = [r for r in rs if r.status_code == 201]
    assert len(ok) <= 2, [r.status_code for r in rs]
    assert len((await ana.get(f"/api/graphs/{gid}/schedules")).json()) <= 100


async def test_el_tope_no_cuenta_programaciones_de_otros_grafos_ni_usuarios(
    watch: Watch, make_user: MakeClient, admin: Client
) -> None:
    ana, luis = await make_user("ana"), await make_user("luis")
    ref, gid, ids = await _setup(ana)
    await add_member(admin, gid, "luis", "editor")
    for _ in range(3):
        assert (
            await luis.post(f"/api/graphs/{gid}/schedules", json=schedule_body(ref, ids))
        ).status_code == 201
    assert len((await ana.get(f"/api/graphs/{gid}/schedules")).json()) == 3
