"""Transform `infra.tor.ip_exit` (conjunto `infra.tor_exits` por FakeContext) y su analizador."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from infra_tests_helpers import PKG, load_module, run_raw, spec

from rastro_sdk import InEntity
from rastro_sdk.datasets import (
    DatasetAccessError,
    DatasetNotReady,
    DatasetRecordIn,
    check_record,
)
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

TID = "infra.tor.ip_exit"
parser = load_module("datasets/tor.py")


async def test_ip_de_salida_true_con_la_fecha_de_la_lista() -> None:
    out, _ = await run_raw(TID, "rastro.IPv4Address", "198.51.100.7", tor=["198.51.100.7"])
    assert [(e.type_id, e.value) for e in out] == [("rastro.IPv4Address", "198.51.100.7")]
    assert out[0].properties["tor_exit"] is True
    assert datetime.fromisoformat(out[0].properties["tor_list_at"]).tzinfo is not None


async def test_ip_que_no_esta_guarda_false_con_fecha() -> None:
    out, _ = await run_raw(TID, "rastro.IPv4Address", "203.0.113.9", tor=["198.51.100.7"])
    assert out[0].properties["tor_exit"] is False and out[0].properties["tor_list_at"]


async def test_ipv6_da_cero_con_aviso_y_no_lee_el_conjunto() -> None:
    out, ctx = await run_raw(TID, "rastro.IPv6Address", "2001:db8::1")  # sin conjunto cargado
    assert out == [] and any(lvl == "warning" and "IPv4" in m for lvl, m in ctx.logs)


async def test_conjunto_sin_descargar_falla_con_mensaje() -> None:
    with pytest.raises(DatasetNotReady, match="aún no se ha descargado"):
        await run_raw(TID, "rastro.IPv4Address", "198.51.100.7")


async def test_conjunto_vacio_pero_cargado_es_false() -> None:
    out, _ = await run_raw(TID, "rastro.IPv4Address", "198.51.100.7", tor=[])
    assert out[0].properties["tor_exit"] is False


async def test_entrada_invalida() -> None:
    with pytest.raises(Exception, match="no es una IP"):
        await run_raw(TID, "rastro.IPv4Address", "no-es-ip", tor=[])


async def test_aviso_si_esta_desactualizada() -> None:
    s = spec(TID)
    ctx = FakeContext(settings={})
    ctx.datasets.allowed = set(s.datasets)
    old = datetime.now(UTC) - timedelta(days=3)
    ctx.datasets.load(
        "infra.tor_exits",
        [DatasetRecordIn("198.51.100.7", "198.51.100.7")],
        generation_at=old,
        refresh_seconds=3600,
    )
    ctx.datasets.mark_stale("infra.tor_exits")
    out = await s.func(InEntity("rastro.IPv4Address", "198.51.100.7", {}, "e"), ctx)
    assert out[0].properties["tor_exit"] is True
    assert any("desactualizada" in m for _, m in ctx.logs)


async def test_no_lee_conjuntos_no_declarados() -> None:
    ctx = FakeContext()
    ctx.datasets.allowed = {"infra.tor_exits"}
    with pytest.raises(DatasetAccessError):
        await ctx.datasets.status("vulns.kev")


def test_el_transform_declara_su_conjunto_y_el_manifiesto_lo_define() -> None:
    assert spec(TID).datasets == ("infra.tor_exits",)
    ds = load_manifest(PKG).manifest["datasets"][0]
    assert (
        ds["id"] == "tor_exits"
        and ds["mode"] == "snapshot"
        and ds["hosts"] == ["check.torproject.org"]
    )
    assert ds["refresh"] == "1h" and ds["max_bytes"] == 1048576


def _parse(tmp_path: Path, text: bytes) -> list[str]:
    f = tmp_path / "list.txt"
    f.write_bytes(text)
    return [
        r.key for r in parser.parse({"https://check.torproject.org/torbulkexitlist": f}, {}, None)
    ]


def test_analizador_ips_unicas_y_basura_fuera(tmp_path: Path) -> None:
    raw = (
        b"198.51.100.7\n# comentario\n\n203.0.113.9\r\n198.51.100.7\n2001:db8::1\n"
        b"no-es-ip\n256.1.1.1\n 192.0.2.4 \n"
    )
    assert _parse(tmp_path, raw) == ["198.51.100.7", "203.0.113.9", "192.0.2.4"]


def test_analizador_vacio_binario_y_sin_salto_final(tmp_path: Path) -> None:
    # sin ninguna IPv4 es un error: el núcleo conserva la generación anterior, no la vacía
    for junk in (b"", b"<html>503</html>", b"# solo comentarios\n2001:db8::1\n"):
        with pytest.raises(ValueError, match="ninguna IPv4"):
            _parse(tmp_path, junk)
    assert _parse(tmp_path, b"\xff\xfe\x00\x01 \x80\n198.51.100.7") == ["198.51.100.7"]


def test_registros_validos_para_el_nucleo(tmp_path: Path) -> None:
    f = tmp_path / "l.txt"
    f.write_text("198.51.100.7\n")
    recs = list(parser.parse({"u": f}, {}, None))
    assert recs and check_record(recs[0]) is None
