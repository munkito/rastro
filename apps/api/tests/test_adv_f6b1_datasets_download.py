"""Adversarial F6b-1 (conjuntos de datos): descargas hostiles (F6b1-05).

Cada ataque debe fallar la actualización con motivo y dejar intacta la generación vigente.
Escrita a ciegas desde REQUIREMENTS.md, docs/api/F6b-1.md y el ADR 0015."""

import gzip
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import respx

from tests.adv_f6b1_support import CSV, ID, URL, Env, count, row, stray_generations, wipe_datasets

GOOD = b"g1;Uno Dos;person;\ng2;Tres Cuatro;organization;\n"


@pytest.fixture
async def env(clean: None, tmp_path: Path) -> AsyncIterator[Env]:
    await wipe_datasets()
    e = Env(tmp_path)
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=GOOD)
        out = await e.run()
    assert out.status == "ok" and out.records == 2
    yield e
    await wipe_datasets()


async def assert_intact(env: Env, out: object) -> None:
    assert getattr(out, "status", None) == "failed", out
    r = await row(ID)
    assert (r.generation, r.records) == (1, 2)
    assert await count(ID, 1) == 2 and await stray_generations(ID) == 0
    assert r.last_error and r.status != "running"
    assert not [p for p in (env.tmp / "tmp").rglob("*") if p.is_file()], "temporales sin borrar"


async def attack(env: Env, **respond: object) -> object:
    with respx.mock() as mock:
        mock.get(URL).respond(**respond)  # type: ignore[arg-type]
        return await env.run()


async def test_body_over_max_bytes(env: Env) -> None:
    """F6b1-05: un cuerpo por encima de max_bytes falla y no toca la generación vigente."""
    out = await attack(env, status_code=200, content=b"x;y;;\n" * 2000)
    await assert_intact(env, out)


async def test_body_exactly_at_limit_plus_one(env: Env) -> None:
    """F6b1-05: el tope se cuenta exacto: max_bytes + 1 falla."""
    out = await attack(env, status_code=200, content=b"a" * 4097)
    await assert_intact(env, out)


async def test_content_length_lies_low(env: Env) -> None:
    """F6b1-05: un Content-Length falso por abajo no esquiva el tope contado al leer."""
    out = await attack(
        env, status_code=200, content=b"k;n;;\n" * 5000, headers={"Content-Length": "10"}
    )
    await assert_intact(env, out)


async def test_content_length_huge_with_small_body(env: Env) -> None:
    """F6b1-05: un Content-Length enorme se rechaza o falla; nunca vacía la generación."""
    out = await attack(env, status_code=200, content=GOOD, headers={"Content-Length": "999999999"})
    r = await row(ID)
    assert r.generation >= 1 and await count(ID, r.generation) >= 2
    assert not isinstance(out, BaseException)


async def test_gzip_bomb_is_capped_after_decompression(env: Env) -> None:
    """F6b1-05: 1 MiB de ceros comprimidos (< 4 KiB) supera el tope al descomprimir."""
    bomb = gzip.compress(b"\0" * (1024 * 1024), 9)
    assert len(bomb) < 4096
    out = await attack(env, status_code=200, content=bomb, headers={"Content-Encoding": "gzip"})
    await assert_intact(env, out)


async def test_gzip_bomb_with_text_lines(env: Env) -> None:
    """F6b1-05: la bomba de líneas válidas (CSV) también se corta por bytes descomprimidos."""
    bomb = gzip.compress(b"k;n;;\n" * 300_000, 9)
    assert len(bomb) < 4096
    out = await attack(env, status_code=200, content=bomb, headers={"Content-Encoding": "gzip"})
    await assert_intact(env, out)


async def test_double_gzip_bomb(env: Env) -> None:
    """F6b1-05: doble capa de gzip declarada («gzip, gzip») tampoco esquiva el tope."""
    inner = gzip.compress(b"\0" * (1024 * 1024), 9)
    out = await attack(
        env, status_code=200, content=gzip.compress(inner, 9),
        headers={"Content-Encoding": "gzip, gzip"},
    )  # fmt: skip
    r = await row(ID)
    assert (r.generation, r.records) == (1, 2) and not isinstance(out, BaseException)


@pytest.mark.parametrize(
    "target",
    [
        "http://lista.example/l.csv",
        "http://evil.example/x",
        "https://10.0.0.1/x",
        "https://127.0.0.1/x",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/x",
        "https://[fd00::1]/x",
        "https://192.168.1.1/x",
        "ftp://lista.example/l.csv",
        "file:///etc/passwd",
        "//127.0.0.1/x",
    ],
)
async def test_redirect_to_forbidden_target_fails(env: Env, target: str) -> None:
    """F6b1-05: redirecciones a http, IP privada/loopback/metadatos o esquemas ajenos fallan."""
    with respx.mock(assert_all_called=False) as mock:
        mock.get(URL).respond(302, headers={"Location": target})
        mock.route().respond(200, content=GOOD)  # si se siguiera, devolvería datos
        out = await env.run()
    await assert_intact(env, out)


async def test_redirect_loop_and_chain_over_limit(env: Env) -> None:
    """F6b1-05: un bucle de redirecciones o una cadena de más de 5 falla."""
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": URL})
        out = await env.run()
    await assert_intact(env, out)
    with respx.mock(assert_all_called=False) as mock:
        for i in range(8):
            src = URL if i == 0 else f"https://lista.example/h{i}"
            mock.get(src).respond(302, headers={"Location": f"https://lista.example/h{i + 1}"})
        mock.get("https://lista.example/h8").respond(200, content=GOOD)
        out = await env.run()
    await assert_intact(env, out)


async def test_redirect_to_public_https_host_outside_hosts_is_allowed(env: Env) -> None:
    """F6b1-05: `hosts` vale para el host inicial; una redirección https pública pasa."""
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": "https://cdn.otro.example/f.csv"})
        mock.get("https://cdn.otro.example/f.csv").respond(200, content=b"n1;Nuevo Nombre;;\n")
        out = await env.run()
    assert out.status == "ok" and out.records == 1


async def test_redirect_target_body_over_limit(env: Env) -> None:
    """F6b1-05: el tope también cuenta en el destino de una redirección."""
    with respx.mock() as mock:
        mock.get(URL).respond(302, headers={"Location": "https://cdn.otro.example/f"})
        mock.get("https://cdn.otro.example/f").respond(200, content=b"a" * 100_000)
        out = await env.run()
    await assert_intact(env, out)


@pytest.mark.parametrize("exc", [httpx.ReadTimeout, httpx.ConnectTimeout, httpx.ConnectError,
                                 httpx.RemoteProtocolError, httpx.ReadError])  # fmt: skip
async def test_network_failures_fail_without_exception(env: Env, exc: type[Exception]) -> None:
    """F6b1-05: timeouts y cortes de red fallan la actualización con motivo; no escapan."""
    with respx.mock() as mock:
        mock.get(URL).mock(side_effect=exc("boom"))
        out = await env.run()
    await assert_intact(env, out)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
async def test_error_status_fails_and_message_has_no_body_nor_full_url(
    env: Env, status: int
) -> None:
    """F6b1-05: un estado distinto de 200 falla con «host + HTTP»; sin cuerpo ni URL completa."""
    out = await attack(env, status_code=status, content=b"TOKEN-SECRETO-DEL-CUERPO-777")
    await assert_intact(env, out)
    err = (await row(ID)).last_error or ""
    assert "TOKEN-SECRETO" not in err and URL not in err and "/l.csv" not in err
    assert "lista.example" in err and len(err) <= 1000


async def test_failure_error_text_is_one_line_and_bounded(env: Env) -> None:
    """F6b1-05: last_error ≤ 1000 caracteres aun con una excepción de mensaje enorme."""
    with respx.mock() as mock:
        mock.get(URL).mock(side_effect=httpx.ConnectError("x" * 50_000))
        out = await env.run()
    await assert_intact(env, out)
    assert len((await row(ID)).last_error or "") <= 1000


async def test_failure_then_recovery_replaces_generation(env: Env) -> None:
    """F6b1-05/07: tras un fallo, la siguiente descarga buena crea la generación 2 entera."""
    await attack(env, status_code=500, content=b"")
    with respx.mock() as mock:
        mock.get(URL).respond(200, content=CSV.encode())
        out = await env.run()
    assert out.status == "ok"
    r = await row(ID)
    assert r.generation == 2 and r.records == 2 and r.last_error is None
    assert await stray_generations(ID) == 0
