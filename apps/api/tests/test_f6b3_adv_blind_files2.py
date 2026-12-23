"""F6b-3 a ciegas (2/2): versión con `HEAD`, fichero vigente que falta o se sustituye, `lookup` con
entradas hostiles, concurrencia, caducidad a 30 días y validación del manifiesto (F6b3-02,
F6b3-03). Contra el paquete `geo` real, con respx y sin red."""

import asyncio
import copy
import os
import shutil
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
import yaml

from rastro_api.core.catalog.service import default_plugins_dir
from rastro_api.core.datasets.refresh import refresh
from rastro_api.core.datasets.registry import DatasetRegistry
from rastro_api.settings import get_settings
from rastro_sdk.datasets import DatasetAccessError, DatasetError
from rastro_sdk.datasets_spec import dataset_specs
from rastro_sdk.errors import CatalogError
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeDatasets
from rastro_worker import datasets_tick
from tests.dataset_fixtures import deps, wipe_datasets
from tests.f6b3_adv_blind_helpers import (
    ASN,
    ASN_URL,
    GOOD_KEY,
    LAST_MOD,
    NEXT_MOD,
    audit_count,
    audit_dump,
    gen_files,
    good_tar,
    lookup_asn,
    make_mmdb,
    prepare,
    put_key,
    reader,
    real_registry,
    row_of,
    run,
    secrets_in,
    serve,
    update_row,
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


@pytest.fixture
async def loaded(registry: DatasetRegistry, tmp_path: Path) -> DatasetRegistry:
    """Conjunto con la generación 1 (AS 64500) ya instalada."""
    assert (await run(registry, tmp_path, serve(good_tar(tmp_path, 64500)))).status == "ok"
    return registry


def _one_file(tmp: Path, generation: int) -> None:
    """Invariante: una sola generación en disco y la fila apunta a ella."""
    files = gen_files(tmp)
    assert len(files) == 1 and files[0].endswith(f"gen-{generation}.mmdb"), files


# --- HEAD y versión (F6b3-03) ----------------------------------------------------------------


async def test_head_same_last_modified_does_not_download(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-03: un `HEAD` con el mismo `Last-Modified` no descarga y deja todo igual."""
    before = await row_of()
    files = {p: (tmp_path / "files" / p).read_bytes() for p in gen_files(tmp_path)}
    gets: list[Any] = []

    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(200, headers={"Last-Modified": LAST_MOD})
        mock.get(ASN_URL).mock(side_effect=lambda r: gets.append(r) or httpx.Response(500))

    out = await run(loaded, tmp_path, setup, now=datetime.now(UTC) + timedelta(days=1))
    after = await row_of()
    assert out.status == "unchanged" and gets == []
    assert after.generation == before.generation
    assert {p: (tmp_path / "files" / p).read_bytes() for p in gen_files(tmp_path)} == files
    assert after.last_success_at and before.last_success_at
    assert after.last_success_at > before.last_success_at  # la comprobación cuenta (30 días)


async def test_head_new_version_replaces_and_deletes_old_file(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: al cambiar de generación se borra el fichero anterior."""
    body = good_tar(tmp_path, 64501)
    assert (await run(loaded, tmp_path, serve(body, last_modified=NEXT_MOD))).status == "ok"
    _one_file(tmp_path, 2)
    assert await lookup_asn(reader(loaded, tmp_path)) == 64501
    assert (await row_of()).generation == 2


@pytest.mark.parametrize(
    "header",
    [None, "", "basura", "x" * 300, "Thu, 99 Foo 2026 25:61:61 GMT", "0", "Mon, 01 Jan 1900"],
    ids=["absent", "empty", "garbage", "long", "impossible", "zero", "ancient"],
)  # fmt: skip
async def test_odd_last_modified_on_head(
    loaded: DatasetRegistry, tmp_path: Path, header: str | None
) -> None:
    """F6b3-03: un `HEAD` sin `Last-Modified` o con una fecha rara no rompe ni borra lo vigente."""
    gets: list[Any] = []
    body = good_tar(tmp_path, 64502)

    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(200, headers={} if header is None else {"Last-Modified": header})

        def get(r: httpx.Request) -> httpx.Response:
            gets.append(r)
            return httpx.Response(200, content=body)

        mock.get(ASN_URL).mock(side_effect=get)

    out = await run(loaded, tmp_path, setup)
    row = await row_of()
    assert out.status in ("ok", "unchanged", "failed")
    if header in (None, ""):
        assert out.status != "unchanged" and gets, "sin versión no se puede afirmar «sin cambio»"
    _one_file(tmp_path, row.generation)
    assert await lookup_asn(reader(loaded, tmp_path)) == (64502 if row.generation == 2 else 64500)


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 503])
async def test_head_errors_keep_the_current_file(
    loaded: DatasetRegistry, tmp_path: Path, status: int
) -> None:
    """F6b3-03: un `HEAD` que falla no toca el fichero vigente ni filtra la clave."""

    def setup(mock: respx.MockRouter) -> None:
        mock.head(ASN_URL).respond(status, content=GOOD_KEY.encode())
        mock.get(ASN_URL).respond(status, content=GOOD_KEY.encode())

    out = await run(loaded, tmp_path, setup)
    row = await row_of()
    assert out.status in ("failed", "unchanged")
    assert row.generation == 1 and await lookup_asn(reader(loaded, tmp_path)) == 64500
    assert secrets_in((row.last_error or "") + await audit_dump()) == []


# --- fichero vigente (F6b3-02) ---------------------------------------------------------------


def _current(tmp: Path) -> Path:
    return tmp / "files" / gen_files(tmp)[0]


async def test_missing_file_means_no_data_and_is_downloaded_again(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: si el fichero vigente falta, `lookup` da «sin datos» y la siguiente actualización
    lo descarga aunque el `HEAD` diga que no cambió."""
    _current(tmp_path).unlink()
    rd = reader(loaded, tmp_path)
    assert await lookup_asn(rd) is None
    assert (await row_of()).generation_at is None
    out = await run(loaded, tmp_path, serve(good_tar(tmp_path, 64500)))
    assert out.status == "ok" and await lookup_asn(rd) == 64500
    assert len(gen_files(tmp_path)) == 1


async def test_missing_file_refresh_without_lookup_first(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: con el fichero borrado y sin `lookup` previo, el `HEAD` no impide bajarlo."""
    _current(tmp_path).unlink()
    out = await run(loaded, tmp_path, serve(good_tar(tmp_path, 64500)))
    assert out.status == "ok" and await lookup_asn(reader(loaded, tmp_path)) == 64500


def _swap_garbage(path: Path, tmp: Path) -> None:
    path.write_bytes(b"\x00" * 4096)


def _swap_symlink(path: Path, tmp: Path) -> None:
    outside = tmp / "outside.mmdb"
    make_mmdb(outside, asn=99999)
    path.unlink()
    path.symlink_to(outside)


def _swap_passwd(path: Path, tmp: Path) -> None:
    path.unlink()
    path.symlink_to("/etc/passwd")


def _swap_dir(path: Path, tmp: Path) -> None:
    path.unlink()
    path.mkdir()


def _swap_empty(path: Path, tmp: Path) -> None:
    path.write_bytes(b"")


@pytest.mark.parametrize(
    "swap", [_swap_garbage, _swap_symlink, _swap_passwd, _swap_dir, _swap_empty],
    ids=["garbage", "symlink_outside", "symlink_passwd", "directory", "empty"],
)  # fmt: skip
async def test_current_file_replaced_behind_our_back(
    loaded: DatasetRegistry, tmp_path: Path, swap: Any
) -> None:
    """F6b3-02: si el fichero vigente se sustituye (basura, enlace, carpeta), `lookup` no sigue el
    enlace ni lanza algo que no sea un error de conjunto, y una versión nueva lo arregla."""
    swap(_current(tmp_path), tmp_path)
    rd = reader(loaded, tmp_path)
    try:
        got = await lookup_asn(rd)
    except DatasetError:
        got = None
    assert got is None, "leyó un fichero que no es el instalado"
    out = await run(loaded, tmp_path, serve(good_tar(tmp_path, 64503), last_modified=NEXT_MOD))
    assert out.status == "ok" and await lookup_asn(rd) == 64503
    assert len([p for p in gen_files(tmp_path) if p.endswith(".mmdb")]) >= 1


async def test_stray_generation_files_are_ignored(loaded: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-02: ficheros sueltos (`gen-99.mmdb` con otro AS) no se leen: manda la generación."""
    folder = _current(tmp_path).parent
    make_mmdb(folder / "gen-99.mmdb", asn=11111)
    make_mmdb(folder / "gen-0.mmdb", asn=22222)
    (folder / "gen-1.mmdb.part").write_bytes(b"x")
    assert await lookup_asn(reader(loaded, tmp_path)) == 64500


async def test_readonly_files_dir_fails_cleanly(loaded: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-02: sin poder escribir en el volumen, falla y la generación vigente queda intacta."""
    folder = _current(tmp_path).parent
    os.chmod(folder, 0o500)
    try:
        body = good_tar(tmp_path, 64504)
        out = await run(loaded, tmp_path, serve(body, last_modified=NEXT_MOD))
        row = await row_of()
        if os.access(folder, os.W_OK):  # ejecutado como root: el chmod no impide escribir
            pytest.skip("el usuario ignora los permisos")
        assert out.status == "failed" and row.generation == 1
        assert await lookup_asn(reader(loaded, tmp_path)) == 64500
    finally:
        os.chmod(folder, 0o700)


# --- lookup (F6b3-02) ------------------------------------------------------------------------

BAD_IPS = [
    "1.2.3.4%eth0", "1.2.3.4/24", "", "1.2.3.4\n", "1.2.3.4\x00",
    "1.2.3.4\x00.evil", "\x00", "a" * 100_000, "9" * 5000, "999.1.1.1", "1.2.3", "1.2.3.4.5",
    "0x7f.0.0.1", "1.2.3.04", "::g", "[::1]", "::1%", "1.2.3.4%25", "fe80::1%eth0%eth1",
    "\uff11.\uff12.\uff13.\uff14", "1,2,3,4", "localhost", "-1.2.3.4", "1.2.3.4:80",
    "::ffff:1.2.3.4/96",
]  # fmt: skip


@pytest.mark.parametrize("ip", BAD_IPS)
async def test_lookup_malformed_ip_is_value_error(
    loaded: DatasetRegistry, tmp_path: Path, ip: str
) -> None:
    """F6b3-02: `lookup` con algo que no es una IP lanza `ValueError`, nunca otra cosa."""
    with pytest.raises(ValueError):
        await reader(loaded, tmp_path).lookup(ASN, ip)


@pytest.mark.parametrize("ip", ["::ffff:1.2.3.4", "2001:db8::1", "::1", "::"])
async def test_lookup_v6_and_mapped_on_ipv4_base(
    loaded: DatasetRegistry, tmp_path: Path, ip: str
) -> None:
    """F6b3-02: una IPv6 sobre una base IPv4 da «sin datos» (o el mapeado, si lo resuelve), sin
    excepciones raras."""
    try:
        got = await lookup_asn(reader(loaded, tmp_path), ip)
    except ValueError:
        got = None
    assert got in (None, 64500)
    if ip != "::ffff:1.2.3.4":
        assert got is None


@pytest.mark.parametrize("ip", ["1.2.4.1", "0.0.0.1", "255.255.255.255", "10.0.0.1", "127.0.0.1"])
async def test_lookup_outside_networks_is_none(
    loaded: DatasetRegistry, tmp_path: Path, ip: str
) -> None:
    """F6b3-02: una IP sin red registrada devuelve `None`."""
    assert await reader(loaded, tmp_path).lookup(ASN, ip) is None


@pytest.mark.parametrize(
    "dataset_id",
    ["geo.../etc/passwd", "../geo.geolite2_asn", "geo.geolite2_asn/../x", "geo.geolite2_asn\x00",
     "", "geo", "GEO.GEOLITE2_ASN", "geo.geolite2_city", "geo.nope"],
)  # fmt: skip
async def test_lookup_bad_or_undeclared_dataset_id(
    loaded: DatasetRegistry, tmp_path: Path, dataset_id: str
) -> None:
    """F6b3-02: un id con `..`, nulo o no declarado se rechaza sin tocar el disco."""
    with pytest.raises(DatasetAccessError):
        await reader(loaded, tmp_path).lookup(dataset_id, "1.2.3.4")


async def test_lookup_before_any_download(registry: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-02: sin descarga previa, `lookup` da «sin datos» (None o `DatasetNotReady`)."""
    assert await lookup_asn(reader(registry, tmp_path)) is None


@pytest.mark.parametrize("ip", ["1.2.3.4%eth0", "1.2.3.4\x00", "a" * 5000, "::g", ""])
async def test_fake_reader_matches_real_on_bad_ips(ip: str) -> None:
    """F6b3-04 (SDK): el lector falso lanza `ValueError` como el real."""
    fake = FakeDatasets()
    fake.load_networks("geo.geolite2_asn", {"1.2.3.0/24": {"autonomous_system_number": 1}})
    with pytest.raises(ValueError):
        await fake.lookup("geo.geolite2_asn", ip)


# --- concurrencia ----------------------------------------------------------------------------


async def test_concurrent_refreshes_leave_one_consistent_generation(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: tres actualizaciones a la vez: una gana, las otras esperan o ceden, y queda un
    solo fichero coherente con la fila."""
    body = good_tar(tmp_path, 64505)
    with respx.mock(assert_all_called=False) as mock:
        mock.head(ASN_URL).respond(200, headers={"Last-Modified": NEXT_MOD})
        mock.get(ASN_URL).respond(200, content=body, headers={"Last-Modified": NEXT_MOD})
        d = deps(loaded, tmp_path, master_key=b"m" * 32, files_root=str(tmp_path / "files"))
        outs = await asyncio.gather(*[refresh(d, ASN, package_on=True) for _ in range(3)])
    assert {o.status for o in outs} <= {"ok", "busy", "unchanged"} and "ok" in {
        o.status for o in outs
    }
    row = await row_of()
    _one_file(tmp_path, row.generation)
    assert await lookup_asn(reader(loaded, tmp_path)) == 64505


async def test_lookups_during_a_generation_swap_never_fail(
    loaded: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-02: mientras se cambia de generación, `lookup` da el AS viejo, el nuevo o «sin datos»,
    nunca una excepción."""
    body = good_tar(tmp_path, 64506)
    seen: list[int | None] = []
    rd = reader(loaded, tmp_path)
    stop = asyncio.Event()

    async def spam() -> None:
        while not stop.is_set():
            seen.append(await lookup_asn(rd))
            await asyncio.sleep(0)

    task = asyncio.create_task(spam())
    out = await run(loaded, tmp_path, serve(body, last_modified=NEXT_MOD))
    stop.set()
    await task
    assert out.status == "ok" and set(seen) <= {64500, 64506, None} and seen
    assert await lookup_asn(rd) == 64506
    _one_file(tmp_path, 2)


# --- 30 días (F6b3-03) -----------------------------------------------------------------------


class _Redis:
    async def enqueue_job(self, *a: Any, **kw: Any) -> None:
        return None


@pytest.fixture
def files_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    monkeypatch.setenv("RASTRO_DATASET_FILES_DIR", str(tmp_path / "files"))
    get_settings.cache_clear()
    yield
    monkeypatch.undo()
    get_settings.cache_clear()


async def _age(delta: timedelta) -> None:
    then = datetime.now(UTC) - delta
    await update_row(last_success_at=then, generation_at=then)


async def _tick(registry: DatasetRegistry) -> None:
    await datasets_tick.datasets_tick({"datasets": registry, "redis": _Redis()})


@pytest.mark.usefixtures("files_env")
async def test_29_days_keeps_the_file(loaded: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-03: a un minuto de los 30 días el fichero sigue y no se audita caducidad."""
    base = await audit_count("dataset.expired")
    await _age(timedelta(days=30) - timedelta(minutes=1))
    await _tick(loaded)
    assert (await row_of()).generation_at is not None and len(gen_files(tmp_path)) == 1
    assert await lookup_asn(reader(loaded, tmp_path)) == 64500
    assert await audit_count("dataset.expired") == base


@pytest.mark.usefixtures("files_env")
@pytest.mark.parametrize(
    "age", [timedelta(days=30, minutes=1), timedelta(days=31), timedelta(days=900)]
)
async def test_over_30_days_deletes_file_and_audits_once(
    loaded: DatasetRegistry, tmp_path: Path, age: timedelta
) -> None:
    """F6b3-03: pasados 30 días el fichero se borra, el conjunto queda «sin datos» y se audita
    `dataset.expired` una sola vez, sin la clave."""
    base = await audit_count("dataset.expired")
    await _age(age)
    await _tick(loaded)
    await _tick(loaded)
    row = await row_of()
    assert gen_files(tmp_path) == [] and row.generation_at is None
    assert await lookup_asn(reader(loaded, tmp_path)) is None
    assert await audit_count("dataset.expired") == base + 1
    assert secrets_in(await audit_dump()) == []
    out = await run(loaded, tmp_path, serve(good_tar(tmp_path, 64507), last_modified=NEXT_MOD))
    assert out.status == "ok" and await lookup_asn(reader(loaded, tmp_path)) == 64507


@pytest.mark.usefixtures("files_env")
async def test_expiry_with_missing_file_or_never_loaded_does_not_crash(
    registry: DatasetRegistry, tmp_path: Path
) -> None:
    """F6b3-03: el barrido no falla con conjuntos sin generación, sin carpeta o con fichero ya
    borrado."""
    base = await audit_count("dataset.expired")
    await _tick(registry)
    await _age(timedelta(days=40))
    await _tick(registry)
    assert gen_files(tmp_path) == [] and await audit_count("dataset.expired") <= base + 1


@pytest.mark.usefixtures("files_env")
async def test_expiry_never_touches_other_datasets(loaded: DatasetRegistry, tmp_path: Path) -> None:
    """F6b3-03: caducar un conjunto no borra el fichero de otro ni conjuntos que no son `file`."""
    other = tmp_path / "files" / "geo.geolite2_city"
    other.mkdir(parents=True)
    make_mmdb(other / "gen-1.mmdb", asn=1)
    await _age(timedelta(days=60))
    await _tick(loaded)
    assert (other / "gen-1.mmdb").exists()


# --- manifiesto (F6b3-02) --------------------------------------------------------------------

MiB = 1024 * 1024


def _geo_with(tmp: Path, change: Any) -> Path:
    dest = tmp / "geo"
    shutil.copytree(default_plugins_dir() / "geo", dest, ignore=shutil.ignore_patterns("tests"))
    manifest = yaml.safe_load((dest / "package.yaml").read_text())
    change(manifest["datasets"][0], manifest)
    (dest / "package.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True))
    return dest


def _set(**kv: Any) -> Any:
    return lambda d, m: d.update(copy.deepcopy(kv))


def _drop(key: str) -> Any:
    return lambda d, m: d.pop(key)


BAD_SPECS = {
    "id_traversal": _set(id="../evil"),
    "id_slash": _set(id="a/b"),
    "id_upper": _set(id="UPPER"),
    "id_long": _set(id="x" * 80),
    "two_urls": _set(urls=["https://download.maxmind.com/a", "https://download.maxmind.com/b"]),
    "no_urls": _set(urls=[]),
    "format_csv": _set(format="csv"),
    "no_format": _drop("format"),
    "over_ceiling": _set(max_bytes=128 * MiB + 1),
    "http_url": _set(urls=["http://download.maxmind.com/x"]),
    "other_host": _set(urls=["https://evil.example/x"]),
    "creds_in_url": _set(urls=["https://u:p@download.maxmind.com/x"]),
    "unknown_auth": _set(auth="basic"),
    "day_urls_in_file": _set(day_urls="datasets/geolite2.py:urls_for_day"),
    "source_without_key": _set(source="nominatim"),
    "snapshot_with_format": _set(mode="snapshot"),
    "missing_source": _set(source="nadie"),
}


@pytest.mark.parametrize("name", sorted(BAD_SPECS))
def test_bad_file_dataset_manifest_is_rejected(tmp_path: Path, name: str) -> None:
    """F6b3-02: el manifiesto rechaza id con `..`, 0 o 2 URL, formato ausente o raro, techo de
    128 MiB superado, URL fuera de `hosts` o `http`, `auth` desconocido y fuente sin clave."""
    pkg_dir = _geo_with(tmp_path, BAD_SPECS[name])
    with pytest.raises(CatalogError):
        dataset_specs(load_manifest(pkg_dir))


def test_file_dataset_at_exactly_the_ceiling_is_accepted(tmp_path: Path) -> None:
    """F6b3-02: 128 MiB justos valen; un byte más no (el techo es del modo file)."""
    specs = dataset_specs(load_manifest(_geo_with(tmp_path, _set(max_bytes=128 * MiB))))
    assert specs[0].max_bytes == 128 * MiB and specs[0].mode == "file"
