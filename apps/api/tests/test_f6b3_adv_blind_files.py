"""F6b-3 a ciegas (1/2): tar.gz y MMDB hostiles, descargas, redirecciones, claves y errores HTTP de
los conjuntos en fichero con clave (F6b3-01, F6b3-02, F6b3-03). Contra el paquete `geo` real, con
respx y sin red."""

import base64
import tarfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_api.core.datasets.registry import DatasetRegistry
from tests.dataset_fixtures import wipe_datasets
from tests.f6b3_adv_blind_helpers import (
    ASN_URL,
    GOOD_KEY,
    LAST_MOD,
    NEXT_MOD,
    audit_dump,
    bomb_tar,
    gen_files,
    good_tar,
    link,
    lookup_asn,
    make_mmdb,
    prepare,
    put_key,
    reader,
    real_registry,
    reg,
    row_of,
    run,
    secrets_in,
    serve,
    stray_files,
    tar_gz,
)


@pytest.fixture(autouse=True)
async def _wipe(clean: None) -> AsyncIterator[None]:
    await wipe_datasets()
    yield
    await wipe_datasets()


@pytest.fixture
async def registry() -> DatasetRegistry:
    r = real_registry()
    await prepare(r)
    await put_key(GOOD_KEY)
    return r


def _mm(tmp: Path) -> bytes:
    return make_mmdb(tmp / "ok.mmdb", asn=64999)


def _hostile(tmp: Path) -> dict[str, bytes]:
    mm = _mm(tmp)
    return {
        "symlink_only": tar_gz([link("x/db.mmdb", "/etc/passwd", tarfile.SYMTYPE)]),
        "symlink_to_mmdb": tar_gz([link("x/db.mmdb", "../../other.mmdb", tarfile.SYMTYPE)]),
        "hardlink_only": tar_gz([link("x/db.mmdb", "/etc/passwd", tarfile.LNKTYPE)]),
        "device": tar_gz([reg("x/db.mmdb", b"", type=tarfile.CHRTYPE)]),
        "fifo": tar_gz([reg("x/db.mmdb", b"", type=tarfile.FIFOTYPE)]),
        "directory_named_mmdb": tar_gz([reg("x/db.mmdb", b"", type=tarfile.DIRTYPE)]),
        "two_mmdb": tar_gz([reg("a/one.mmdb", mm), reg("b/two.mmdb", mm)]),
        "none": tar_gz([reg("x/README.txt", b"hola")]),
        "empty_tar": tar_gz([]),
        "empty_mmdb": tar_gz([reg("x/db.mmdb", b"")]),
        "garbage_mmdb": tar_gz([reg("x/db.mmdb", b"no soy un mmdb" * 100)]),
        "truncated_mmdb": tar_gz([reg("x/db.mmdb", mm[: len(mm) // 2])]),
        "wrong_marker_mmdb": tar_gz([reg("x/db.mmdb", mm.replace(b"MaxMind.com", b"Nobody.xyz"))]),
        "bomb": bomb_tar(130 * 1024 * 1024),
        "plain_tar_not_gzip": _plain_tar(mm),
        "html_error_page": b"<html><body>503 mantenimiento</body></html>",
        "empty_body": b"",
        "random_bytes": bytes(range(256)) * 50,
        "truncated_gzip": tar_gz([reg("x/db.mmdb", mm)])[:60],
        "truncated_half": _half(mm),
        "huge_declared_member": _huge_declared(),
    }


def _half(mm: bytes) -> bytes:
    full = tar_gz([reg("x/db.mmdb", mm)])
    return full[: len(full) // 2]


def _plain_tar(mm: bytes) -> bytes:
    import io

    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo("x/db.mmdb")
        info.size = len(mm)
        tf.addfile(info, io.BytesIO(mm))
    return buf.getvalue()


def _huge_declared() -> bytes:
    """Cabecera que dice 1 TiB y solo trae unos bytes (tar truncado)."""
    import gzip

    info = tarfile.TarInfo("x/db.mmdb")
    info.size = 1 << 40
    return gzip.compress(info.tobuf(tarfile.GNU_FORMAT) + b"abc")


CASES = [
    "symlink_only", "symlink_to_mmdb", "hardlink_only",
    "device", "fifo", "directory_named_mmdb", "two_mmdb", "none", "empty_tar", "empty_mmdb",
    "garbage_mmdb", "truncated_mmdb", "wrong_marker_mmdb", "bomb", "plain_tar_not_gzip",
    "html_error_page", "empty_body", "random_bytes", "truncated_gzip", "truncated_half",
    "huge_declared_member",
]  # fmt: skip


@pytest.mark.parametrize("name", ["../evil.mmdb", "a/../../../evil.mmdb", "/rastro-abs/evil.mmdb"])
async def test_member_with_path_tricks_never_escapes(
    registry: DatasetRegistry, tmp_path: Path, name: str
) -> None:
    """F6b3-02: un miembro con `..` o ruta absoluta se rechaza o se lee sin usar su ruta: no se
    escribe nada fuera de la carpeta del conjunto."""
    out = await run(registry, tmp_path, serve(tar_gz([reg(name, _mm(tmp_path))])))
    assert out.status in ("ok", "failed")
    assert stray_files(tmp_path) == []
    assert len(gen_files(tmp_path)) == (1 if out.status == "ok" else 0)


@pytest.mark.parametrize("case", CASES)
async def test_hostile_archive_first_load_leaves_dataset_without_data(
    registry: DatasetRegistry, tmp_path: Path, case: str
) -> None:
    """F6b3-02: un archivo hostil o que no es MMDB no instala nada ni deja restos."""
    out = await run(registry, tmp_path, serve(_hostile(tmp_path)[case]))
    row = await row_of()
    assert out.status == "failed", row.last_error
    assert row.generation == 0 and row.generation_at is None
    assert row.last_error and not secrets_in(row.last_error)
    assert gen_files(tmp_path) == []
    assert await lookup_asn(reader(registry, tmp_path)) is None


@pytest.mark.parametrize("case", CASES)
async def test_hostile_archive_keeps_previous_generation(
    registry: DatasetRegistry, tmp_path: Path, case: str
) -> None:
    """F6b3-02: un fichero que no es MMDB válido deja la generación anterior intacta."""
    first = await run(registry, tmp_path, serve(good_tar(tmp_path, asn=64500)))
    assert first.status == "ok"
    before = {p: (tmp_path / "files" / p).read_bytes() for p in gen_files(tmp_path)}
    out = await run(registry, tmp_path, serve(_hostile(tmp_path)[case], last_modified=NEXT_MOD))
    row = await row_of()
    assert out.status == "failed", row.last_error
    assert row.generation == 1
    assert {p: (tmp_path / "files" / p).read_bytes() for p in gen_files(tmp_path)} == before
    assert await lookup_asn(reader(registry, tmp_path)) == 64500


@pytest.mark.parametrize(
    "extra",
    [
        link("x/other.mmdb", "/etc/passwd", tarfile.SYMTYPE),
        link("x/other.mmdb", "x/db.mmdb", tarfile.LNKTYPE),
        reg("x/dev.mmdb", b"", type=tarfile.CHRTYPE),
        reg("../x/leak.txt", b"zzz"),
    ],
    ids=["symlink", "hardlink", "device", "traversal_txt"],
)
async def test_extra_hostile_member_next_to_good_db(
    registry: DatasetRegistry, tmp_path: Path, extra: Any
) -> None:
    """F6b3-02: junto a un MMDB bueno, un miembro no regular o con `..` se rechaza todo o se
    ignora; nunca se instala otra cosa ni se escribe fuera."""
    body = tar_gz([reg("x/db.mmdb", _mm(tmp_path)), extra])
    out = await run(registry, tmp_path, serve(body))
    row = await row_of()
    if out.status == "ok":
        assert await lookup_asn(reader(registry, tmp_path)) == 64999
        assert len(gen_files(tmp_path)) == 1
    else:
        assert out.status == "failed" and row.generation == 0 and gen_files(tmp_path) == []
    assert not (tmp_path / "x").exists() and not (tmp_path.parent / "x").exists()


async def test_thousands_of_members_is_bounded(registry: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-02: miles de miembros no cuelgan ni agotan la memoria; acaba bien o falla limpio."""
    members = [reg(f"junk/f{i}.txt", b"") for i in range(30000)]
    members.append(reg("x/db.mmdb", _mm(tmp_path)))
    out = await run(registry, tmp_path, serve(tar_gz(members)), parse_timeout=60.0)
    row = await row_of()
    assert out.status in ("ok", "failed")
    if out.status == "ok":
        assert await lookup_asn(reader(registry, tmp_path)) == 64999
    else:
        assert row.generation == 0 and gen_files(tmp_path) == []


@pytest.mark.parametrize(
    "meta",
    [
        {"database_type": "X" * 5000},
        {"database_type": ""},
        {"languages": ["es"] * 500},
        {"description": {"es": "d" * 20000}},
    ],
    ids=["type_huge", "type_empty", "many_languages", "description_huge"],
)
async def test_odd_mmdb_metadata_is_handled(
    registry: DatasetRegistry, tmp_path: Path, meta: dict[str, Any]
) -> None:
    """F6b3-02: metadata rara en un MMDB válido: o se instala y se lee, o falla sin romper."""
    body = tar_gz([reg("x/db.mmdb", make_mmdb(tmp_path / "m.mmdb", asn=64777, **meta))])
    out = await run(registry, tmp_path, serve(body))
    row = await row_of()
    assert out.status in ("ok", "failed")
    if out.status == "ok":
        assert await lookup_asn(reader(registry, tmp_path)) == 64777
    else:
        assert row.generation == 0 and gen_files(tmp_path) == []


async def test_ipv6_database_is_installed_and_read(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: un MMDB IPv6 válido también se instala y se consulta."""
    body = tar_gz([reg("x/db.mmdb", make_mmdb(tmp_path / "v6.mmdb", v6=True, asn=64600))])
    assert (await run(registry, tmp_path, serve(body))).status == "ok"
    rd = reader(registry, tmp_path)
    assert await lookup_asn(rd, "2001:db8::1") == 64600
    assert await lookup_asn(rd, "2001:db9::1") is None


# --- tamaño ----------------------------------------------------------------------------------


async def test_download_over_max_bytes_is_refused(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: una descarga mayor que `max_bytes` (16 MiB en ASN) falla y no instala nada."""
    import os

    body = os.urandom(17 * 1024 * 1024)
    out = await run(registry, tmp_path, serve(body))
    row = await row_of()
    assert out.status == "failed" and row.generation == 0 and gen_files(tmp_path) == []


async def test_declared_content_length_over_max_bytes(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: un `Content-Length` enorme se rechaza (con cuerpo corto)."""

    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(200, headers={"Last-Modified": LAST_MOD})
        mock.get(ASN_URL).respond(
            200, content=b"x", headers={"Content-Length": str(500 * 1024 * 1024)}
        )

    out = await run(registry, tmp_path, setup)
    assert out.status == "failed" and (await row_of()).generation == 0


async def test_streamed_body_without_length_over_cap(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: sin `Content-Length`, el tope se cuenta al leer."""

    def setup(mock: respx.MockRouter) -> None:
        mock.get(ASN_URL).respond(200, stream=httpx.ByteStream(b"\x1f\x8b" + b"z" * (18 << 20)))

    out = await run(registry, tmp_path, setup)
    assert out.status == "failed" and gen_files(tmp_path) == []


# --- redirecciones ---------------------------------------------------------------------------


async def test_redirect_to_other_host_does_not_carry_the_key(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-01: la redirección a otro host (el almacén de MaxMind) no lleva `Authorization`."""
    seen: dict[str, Any] = {}
    body = good_tar(tmp_path)

    def store(request: httpx.Request) -> httpx.Response:
        seen.update(request.headers)
        return httpx.Response(200, content=body)

    def setup(mock: respx.MockRouter) -> None:
        mock.get(ASN_URL).respond(302, headers={"Location": "https://r2.example/store/db.tar.gz"})
        mock.get("https://r2.example/store/db.tar.gz").mock(side_effect=store)

    out = await run(registry, tmp_path, setup)
    assert seen and not any(k.lower() == "authorization" for k in seen)
    assert out.status == "ok"


@pytest.mark.parametrize(
    "location",
    ["http://download.maxmind.com/x.tar.gz", "http://r2.example/x", "https://127.0.0.1/x",
     "https://10.0.0.5/x", "https://[::1]/x", "ftp://r2.example/x", "file:///etc/passwd"],
)  # fmt: skip
async def test_redirect_to_http_or_internal_is_refused(
    registry: DatasetRegistry, tmp_path: Path, location: str
) -> None:
    """F6b3-01: redirección a http, red interna u otro esquema: falla y nadie recibe la clave."""
    others: list[httpx.Request] = []

    def spy(request: httpx.Request) -> httpx.Response:
        others.append(request)
        return httpx.Response(200, content=good_tar(tmp_path))

    def setup(mock: respx.MockRouter) -> None:
        mock.get(ASN_URL).respond(302, headers={"Location": location})
        mock.route().mock(side_effect=spy)

    out = await run(registry, tmp_path, setup)
    assert out.status == "failed" and (await row_of()).generation == 0
    assert gen_files(tmp_path) == [] and others == []


async def test_redirect_loop_is_cut(registry: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-02: una cadena de redirecciones sin fin termina en fallo (5 como mucho)."""

    def setup(mock: respx.MockRouter) -> None:
        mock.get(ASN_URL).respond(302, headers={"Location": ASN_URL})

    assert (await run(registry, tmp_path, setup)).status == "failed"


# --- claves ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "stored",
    ["sinsepar", ":clave", "123456:", ":", "123456:abc\nX-Injected: 1", "123456:abc\r\nHost: x",
     "   "],
)  # fmt: skip
async def test_malformed_key_fails_without_request(tmp_path: Path, stored: str) -> None:
    """F6b3-01: una clave con otra forma que `id_de_cuenta:clave` falla sin pedir nada."""
    registry = real_registry()
    await prepare(registry)
    await put_key(stored)
    calls: list[httpx.Request] = []

    def setup(mock: respx.MockRouter) -> None:
        mock.route().mock(side_effect=lambda r: calls.append(r) or httpx.Response(200))

    out = await run(registry, tmp_path, setup)
    row = await row_of()
    assert calls == [], "hizo una petición con una clave mal formada"
    assert out.status == "failed" and row.generation == 0
    assert row.last_error and "maxmind" in row.last_error.lower()


@pytest.mark.parametrize("source", [None, "ipinfo", "maxmind2", "geo"])
async def test_missing_or_other_source_key_fails_without_request(
    tmp_path: Path, source: str | None
) -> None:
    """F6b3-01: sin clave de `maxmind` (o con la de otra) no se pide nada."""
    registry = real_registry()
    await prepare(registry)
    if source:
        await put_key(GOOD_KEY, source)
    calls: list[httpx.Request] = []

    def setup(mock: respx.MockRouter) -> None:
        mock.route().mock(side_effect=lambda r: calls.append(r) or httpx.Response(200))

    out = await run(registry, tmp_path, setup)
    row = await row_of()
    assert calls == [] and out.status in ("failed", "off")
    assert row.generation == 0 and not secrets_in(row.last_error or "")
    if out.status == "failed":
        assert "maxmind" in (row.last_error or "").lower()


async def test_no_master_key_fails_without_request(tmp_path: Path) -> None:
    """F6b3-01: el worker sin clave maestra no puede leer la clave: falla sin pedir nada."""
    registry = real_registry()
    await prepare(registry)
    await put_key(GOOD_KEY)
    calls: list[Any] = []

    def setup(mock: respx.MockRouter) -> None:
        mock.route().mock(side_effect=lambda r: calls.append(r) or httpx.Response(200))

    out = await run(registry, tmp_path, setup, master_key=None)
    assert calls == [] and out.status in ("failed", "off")
    assert not secrets_in((await row_of()).last_error or "")


@pytest.mark.parametrize("stored", ["123456:abc", "123456:ab:cd", "7:" + "k" * 64, "0:x"])
async def test_valid_key_is_sent_as_basic(tmp_path: Path, stored: str) -> None:
    """F6b3-01: la clave válida sale tal cual en `Authorization: Basic` (también con `:` dentro)."""
    registry = real_registry()
    await prepare(registry)
    await put_key(stored)
    seen: list[str] = []

    def spy(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization", ""))
        return httpx.Response(200, content=good_tar(tmp_path), headers={"Last-Modified": LAST_MOD})

    def setup(mock: respx.MockRouter) -> None:
        mock.get(ASN_URL).mock(side_effect=spy)

    assert (await run(registry, tmp_path, setup)).status == "ok"
    assert seen == ["Basic " + base64.b64encode(stored.encode()).decode()]


@pytest.mark.parametrize("status", [401, 403, 429, 500, 502, 503])
async def test_http_errors_fail_cleanly_and_do_not_leak_the_key(
    registry: DatasetRegistry,
    tmp_path: Path,
    status: int,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """F6b3-01: 401/403/429/5xx dejan `failed`; la clave no sale ni en `last_error`, ni en la
    auditoría ni en los registros, aunque el servidor la devuelva en el cuerpo."""
    echo = f"Basic {base64.b64encode(GOOD_KEY.encode()).decode()} {GOOD_KEY}".encode()

    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(status, content=echo, headers={"Retry-After": "3600"})
        mock.get(ASN_URL).respond(status, content=echo, headers={"Retry-After": "3600"})

    out = await run(registry, tmp_path, setup)
    row = await row_of()
    assert out.status == "failed" and row.generation == 0 and gen_files(tmp_path) == []
    assert row.last_error
    leaked = secrets_in(row.last_error or "") + secrets_in(await audit_dump())
    leaked += secrets_in(capsys.readouterr().out) + secrets_in(caplog.text)
    assert leaked == []


async def test_success_path_does_not_leak_the_key(
    registry: DatasetRegistry,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """F6b3-01: ni siquiera en una descarga buena aparece la clave en auditoría o registros."""
    assert (await run(registry, tmp_path, serve(good_tar(tmp_path)))).status == "ok"
    row = await row_of()
    assert secrets_in(f"{row.last_error}{row.etag}{row.last_modified}") == []
    assert secrets_in(await audit_dump()) == []
    assert secrets_in(capsys.readouterr().out + caplog.text) == []
