"""Adversarial F6b-1 (conjuntos de datos): analizadores hostiles y registros inválidos (F6b1-06).

Usa el paquete de prueba `dtest` (analizador con comportamientos `oom`, `loop`, `raise`, `noise`,
`many`, `bad`, `big`). Escrita a ciegas desde REQUIREMENTS.md y docs/api/F6b-1.md."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import respx

from tests.adv_f6b1_support import ID, URL, Env, count, row, stray_generations, wipe_datasets

GOOD = b"g1;Uno Dos;person;\ng2;Tres Cuatro;organization;\n"


@pytest.fixture
async def env(clean: None, tmp_path: Path) -> AsyncIterator[Env]:
    await wipe_datasets()
    e = Env(tmp_path, max_bytes=65536, max_records=1000)
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        assert (await e.run()).status == "ok"
    yield e
    await wipe_datasets()


async def go(env: Env, body: bytes, behavior: str = "ok", **over: Any) -> Any:
    await env.set_settings(ID, {"behavior": behavior})
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=body)
        return await env.run(**over)


def children() -> list[str]:
    found: list[str] = []
    for task in Path("/proc/self/task").iterdir():
        found += (task / "children").read_text().split()
    return found


async def intact(env: Env, out: Any) -> None:
    assert not isinstance(out, BaseException), repr(out)
    assert out.status == "failed", out
    r = await row(ID)
    assert (r.generation, r.records) == (1, 2) and await count(ID, 1) == 2
    assert await stray_generations(ID) == 0 and r.last_error and r.status != "running"
    assert not [p for p in (env.tmp / "tmp").rglob("*") if p.is_file()]


def lines(n: int, bad: set[int] | None = None, tpl: str = "k{i};Nombre {i};person;") -> bytes:
    bad = bad or set()
    return "\n".join(f"b{i};x;;" if i in bad else tpl.format(i=i) for i in range(n)).encode()


async def test_parser_over_memory_limit_fails_cleanly(env: Env) -> None:
    """F6b1-06: un analizador que reserva 2 GiB muere por RLIMIT_AS; el worker sigue vivo."""
    out = await go(env, GOOD, "oom", mem_mb=256)
    await intact(env, out)


async def test_parser_infinite_loop_is_killed_by_timeout(env: Env) -> None:
    """F6b1-06: un bucle sin fin se corta por CPU/tiempo y no deja procesos hijos."""
    out = await go(env, GOOD, "loop", parse_timeout=3.0)
    await intact(env, out)
    assert children() == []


async def test_parser_exception_fails_and_does_not_leak_message(env: Env) -> None:
    """F6b1-06: una excepción del analizador falla la actualización; solo se guarda su tipo."""
    out = await go(env, GOOD, "raise")
    await intact(env, out)
    assert "12345" not in (await row(ID)).last_error and "secreto" not in (await row(ID)).last_error


async def test_parser_flooding_stdout_does_not_hang_or_fill_memory(env: Env) -> None:
    """F6b1-06: un analizador que escribe sin parar por stdout falla en tiempo acotado."""
    out = await go(env, GOOD, "noise", parse_timeout=5.0)
    await intact(env, out)
    assert children() == []


async def test_more_records_than_max_records_fails(env: Env) -> None:
    """F6b1-06: más registros que `max_records` falla y deja la generación vigente."""
    small = Env(env.tmp / "otro", max_bytes=65536, max_records=100)
    small.registry  # noqa: B018 - paquete aparte con tope 100
    await small.set_settings(ID, {"behavior": "many"})  # 1000 registros
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        out = await small.run()
    assert out.status == "failed" and (await row(ID)).generation == 1


async def test_under_one_percent_discarded_is_ok(env: Env) -> None:
    """F6b1-06: 1 registro inválido de 200 (0,5 %) se descarta con aviso y la carga sigue."""
    out = await go(env, lines(200, {7}), "bad")
    assert out.status == "ok" and out.records == 199
    assert await count(ID, (await row(ID)).generation) == 199


async def test_exactly_one_percent_discarded_is_ok(env: Env) -> None:
    """F6b1-06: «más de un 1 %» falla; 2 inválidos de 200 (1,0 % justo) no."""
    out = await go(env, lines(200, {7, 8}), "bad")
    assert out.status == "ok" and out.records == 198


async def test_over_one_percent_discarded_fails(env: Env) -> None:
    """F6b1-06: 3 inválidos de 200 (1,5 %) fallan la actualización; sigue la generación 1."""
    out = await go(env, lines(200, {1, 50, 150}), "bad")
    await intact(env, out)


async def test_all_records_invalid_fails(env: Env) -> None:
    """F6b1-06: si todo es inválido no se publica una generación vacía."""
    out = await go(env, lines(30, set(range(30))), "bad")
    await intact(env, out)


async def test_oversized_data_record_is_discarded(env: Env) -> None:
    """F6b1-06: `data` de más de 16 KiB se descarta; 3 de 100 superan el 1 % y fallan."""
    out = await go(env, lines(100, {1, 2, 3}), "big")
    await intact(env, out)


async def test_single_oversized_data_among_many_is_ok_and_not_stored(env: Env) -> None:
    """F6b1-06: un solo registro con data > 16 KiB entre 300 se descarta y el resto carga."""
    out = await go(env, lines(300, {5}), "big")
    assert out.status == "ok" and out.records == 299


@pytest.mark.parametrize(
    "bad_line",
    [
        "k;\x00nulo;person;",  # NUL: Postgres no lo admite en texto
        "k;nombre\x07campana;person;",
        "k;nombre‮RLO;person;",
        "k;" + "n" * 513 + ";person;",
        "k" * 257 + ";nombre;person;",
        "k;;person;",
        ";nombre;person;",
        "k;nombre;persona-inexistente;",
        "k;nombre;person;" + "|".join(f"a{i}" for i in range(60)),
        "k;nombre;person;" + "a" * 513,
    ],
)
async def test_invalid_record_variants_never_reach_the_database(env: Env, bad_line: str) -> None:
    """F6b1-06: claves vacías o largas, controles, kind ajeno, demasiados alias: ni se guardan ni
    tumban la carga (1 de 200 se descarta)."""
    body = lines(199) + b"\n" + bad_line.encode()
    out = await go(env, body)
    assert not isinstance(out, BaseException), repr(out)
    if out.status == "ok":
        gen = (await row(ID)).generation
        assert await count(ID, gen) == 199
    else:
        await intact(env, out)


async def test_duplicate_keys_do_not_corrupt_generation(env: Env) -> None:
    """F6b1-06/07: claves repetidas no dejan una generación a medias ni lanzan al exterior."""
    out = await go(env, b"d;Uno;;\nd;Dos;;\n" + lines(50))
    assert not isinstance(out, BaseException), repr(out)
    r = await row(ID)
    assert await count(ID, r.generation) == r.records and await stray_generations(ID) == 0
    assert r.records > 0


async def test_worker_survives_a_sequence_of_hostile_parsers(env: Env) -> None:
    """F6b1-06: tras oom, bucle y excepción seguidos, una carga buena funciona."""
    for behavior, over in (
        ("oom", {"mem_mb": 256}),
        ("loop", {"parse_timeout": 2.0}),
        ("raise", {}),
    ):
        await intact(env, await go(env, GOOD, behavior, **over))
    out = await go(env, GOOD + b"g3;Cinco Seis;;\n")
    assert out.status == "ok" and out.records == 3 and (await row(ID)).generation == 2


async def test_bidi_override_in_name_is_rejected(env: Env) -> None:
    """F6b1-06 (interpretación): U+202E en un nombre permite suplantar texto al pintarlo; el SDK
    pide nombres «sin caracteres de control» y un invisible de formato se asimila a uno."""
    out = await go(env, lines(199) + "\nk;nombre\u202eRLO;person;".encode())
    assert out.status == "ok" and out.records == 199
