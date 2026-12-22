"""Adversarial (F6b1-19, F6b1-20): ids y hashes mal formados dan error sin petición."""

from datetime import UTC, datetime

import httpx
import pytest
import respx
from vulns_adv_support import BAD, attempt, call, jresp, props

from rastro_sdk.datasets import DatasetRecordIn
from rastro_sdk.testing import FakeContext

CVE_TRANSFORMS = ["vulns.kev.cve", "vulns.epss.cve", "vulns.osv.cve"]
BAD_CVES = [
    "",
    " ",
    "CVE",
    "CVE-",
    "CVE-2021",
    "CVE-2021-",
    "CVE-2021-1",
    "CVE-2021-123",
    "CVE-21-1234",
    "CVE-20211-1234",
    "CVE-2021-44228,CVE-2020-0001",
    "CVE-2021-44228&limit=1000",
    "CVE-2021-44228/../x",
    "CVE-2021-44228?x=1",
    "CVE-2021-44228#a",
    "CVE-2021-44228 CVE-2020-0001",
    "CVE_2021_44228",
    "CVE-\uff12\uff10\uff12\uff11-44228",
    "CVE-2021-\u0664\u0664\u0662\u0662\u0668",
    "GHSA-xxxx-yyyy-zzzz",
    "ghsa-xxxx-yyyy-zzzz",
    "PYSEC-2021-1",
    "2021-44228",
    "CVE-2021-" + "1" * 300,
    "CVE-" + "9" * 300 + "-1234",
    "A" * 5000,
    "CVE-2021-44228\x00",
    "CVE-2021-44228%0d%0a",
    "../../etc/passwd",
]


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        m.route().mock(return_value=jresp({"data": [], "status": "OK"}))
        yield m


# El analizador no es público: se ofrecen los nombres del feed de CISA y sus variantes en
# snake_case.
KEV_DATA = {
    "dateAdded": "2021-12-10",
    "date_added": "2021-12-10",
    "dueDate": "2021-12-24",
    "due_date": "2021-12-24",
    "knownRansomwareCampaignUse": "Known",
    "ransomware": "Known",
}


def _ctx_kev(*ids: str) -> FakeContext:
    ctx = FakeContext(limit=100)
    ctx.datasets.load(
        "vulns.kev",
        [DatasetRecordIn(key=i, name=i, data=KEV_DATA) for i in ids],
        generation_at=datetime(2026, 12, 20, tzinfo=UTC),
    )
    return ctx


@pytest.mark.parametrize("tid", CVE_TRANSFORMS)
@pytest.mark.parametrize("value", BAD_CVES)
async def test_id_que_no_es_cve_da_error_sin_peticion(net, tid, value):
    """F6b1-19: un id que no es CVE (forma, longitud, listas, Unicode, rutas) da error y 0
    peticiones."""
    kw = {"ctx": _ctx_kev("CVE-2021-44228")} if tid == "vulns.kev.cve" else {}
    out, exc, _ = await attempt(tid, "rastro.CVE", value, **kw)
    assert not isinstance(exc, BAD), f"{tid}({value[:40]!r}) filtró {type(exc).__name__}: {exc}"
    assert exc is not None, f"{tid}({value[:40]!r}) no dio error: {out}"
    assert str(exc).strip()
    assert net.calls.call_count == 0


@pytest.mark.parametrize("tid", ["vulns.epss.cve", "vulns.osv.cve"])
@pytest.mark.parametrize(
    "value", ["cve-2021-44228", " CVE-2021-44228 ", "Cve-2021-44228", "CVE-2021-44228\n"]
)
async def test_cve_en_minuscula_o_con_espacios(net, tid, value):
    """F6b1-19: minúsculas o espacios se normalizan a «CVE-2021-44228» antes de pedirlo."""
    _out, exc, _ = await attempt(tid, "rastro.CVE", value)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for call_ in net.calls:
        raw = str(call_.request.url)
        assert "CVE-2021-44228" in raw and "%0A" not in raw.upper() and "%20" not in raw, raw


@pytest.mark.parametrize("value", ["cve-2021-44228", " CVE-2021-44228 "])
async def test_kev_normaliza_el_id(value):
    """F6b1-19: «cve-2021-44228» está en KEV: kev=true o error, nunca un «no está» por
    mayúsculas."""
    out, exc, _ = await attempt(
        "vulns.kev.cve", "rastro.CVE", value, ctx=_ctx_kev("CVE-2021-44228")
    )
    assert not isinstance(exc, BAD)
    assert exc is not None or props(out, "kev") == [True]


async def test_kev_cve_ausente():
    """F6b1-19: un CVE que no está en KEV no se marca como explotado."""
    out, exc, _ = await attempt(
        "vulns.kev.cve", "rastro.CVE", "CVE-2020-0001", ctx=_ctx_kev("CVE-2021-44228")
    )
    assert exc is None
    assert True not in props(out, "kev")
    assert not props(out, "kev_added") and not props(out, "kev_due")


async def test_kev_presente_trae_fechas_y_ransomware():
    """F6b1-19: KEV suma kev y uso en ransomware (la forma del registro del conjunto no es pública
    en este contrato, así que las fechas no se comprueban)."""
    out, _ = await call(
        "vulns.kev.cve", "rastro.CVE", "CVE-2021-44228", ctx=_ctx_kev("CVE-2021-44228")
    )
    assert props(out, "kev") == [True]
    assert props(out, "kev_ransomware") and props(out, "kev_ransomware") != [False]


async def test_kev_sin_conjunto_descargado():
    """F6b1-09/19: sin conjunto, error que dice que no se ha descargado, no «no está en KEV»."""
    _out, exc, _ = await attempt("vulns.kev.cve", "rastro.CVE", "CVE-2021-44228")
    assert exc is not None and "descargado" in str(exc)


async def test_kev_conjunto_viejo_avisa():
    """F6b1-09: conjunto sin actualizar más de tres intervalos: aviso con la fecha de los datos."""
    ctx = _ctx_kev("CVE-2021-44228")
    ctx.datasets.mark_stale("vulns.kev")
    out, ctx = await call("vulns.kev.cve", "rastro.CVE", "CVE-2021-44228", ctx=ctx)
    assert props(out, "kev") == [True]
    assert any(lvl == "warning" and "2026" in m for lvl, m in ctx.logs), ctx.logs


async def test_kev_registro_con_datos_rotos():
    """F6b1-19: un registro KEV sin fechas o con tipos raros no revienta el transform."""
    ctx = FakeContext(limit=100)
    ctx.datasets.load(
        "vulns.kev", [DatasetRecordIn(key="CVE-2021-44228", name="CVE-2021-44228", data={})]
    )
    _, exc, _ = await attempt("vulns.kev.cve", "rastro.CVE", "CVE-2021-44228", ctx=ctx)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    ctx = FakeContext(limit=100)
    ctx.datasets.load(
        "vulns.kev",
        [
            DatasetRecordIn(
                key="CVE-2021-44228",
                name="x",
                data={"dateAdded": None, "dueDate": 5, "knownRansomwareCampaignUse": [1]},
            )
        ],
    )
    _out, exc, _ = await attempt("vulns.kev.cve", "rastro.CVE", "CVE-2021-44228", ctx=ctx)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"


# --- hashlookup: longitudes y caracteres --------------------------------------------------------
BAD_HASHES = [
    "",
    "a" * 31,
    "a" * 33,
    "a" * 39,
    "a" * 41,
    "a" * 63,
    "a" * 65,
    "a" * 128,
    "g" * 32,
    "g" * 40,
    "z" * 64,
    "a" * 31 + "-",
    "0x" + "a" * 32,
    "a" * 16 + " " + "a" * 15,
    "a" * 32 + "/../x",
    "a" * 32 + "?x=1",
    "a" * 32 + ",b" * 3,
    "\uff41" * 32,  # a de ancho completo
    "\u0660" * 32,  # cifras arábigas
    "a" * 4000,
]


@pytest.mark.parametrize("value", BAD_HASHES)
async def test_hash_longitud_o_caracteres_invalidos(net, value):
    """F6b1-20: un hash de longitud no válida o no hexadecimal da error y 0 peticiones."""
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", value)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    assert exc is not None and str(exc).strip(), out
    assert net.calls.call_count == 0


@pytest.mark.parametrize(
    ("tp", "value"),
    [
        ("rastro.MD5Hash", "a" * 40),
        ("rastro.SHA1Hash", "a" * 32),
        ("rastro.SHA256Hash", "a" * 40),
        ("rastro.MD5Hash", "a" * 64),
    ],
)
async def test_hash_tipo_no_casa_con_la_longitud(net, tp, value):
    """F6b1-20: un MD5 de 40 caracteres: error, o se consulta por su longitud real (sha1), no
    como md5."""
    _out, exc, _ = await attempt("vulns.hashlookup.hash", tp, value)
    assert not isinstance(exc, BAD)
    wanted = {32: "md5", 40: "sha1", 64: "sha256"}[len(value)]
    for c in net.calls:
        assert f"/{wanted}/" in c.request.url.path, c.request.url.path


@pytest.mark.parametrize("n", [32, 40, 64])
async def test_hash_mayusculas_mismo_endpoint(net, n):
    """F6b1-20: un hash en mayúsculas y con espacios alrededor sigue siendo válido y va a su
    endpoint."""
    net.reset()
    net.route().mock(return_value=httpx.Response(404, json={"message": "Non existing"}))
    value = ("AbCdEf" * 11)[:n]
    _out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", f" {value} ")
    assert exc is None, f"{type(exc).__name__}: {exc}"
    path = net.calls.last.request.url.path
    assert path.endswith(
        (
            "/lookup/md5/" + value.lower(),
            "/lookup/sha1/" + value.lower(),
            "/lookup/sha256/" + value.lower(),
        )
    ) or path.lower().endswith(value.lower()), path
