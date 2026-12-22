"""Adversarial (F6b1-12, F6b1-13, F6b1-19, F6b1-20): EPSS, OSV y hashlookup con respuestas
ajenas."""

import math

import httpx
import pytest
import respx
from vulns_adv_support import BAD, attempt, call, dump, jresp, props

from rastro_sdk.errors import QuotaExhausted

CVE = "CVE-2021-44228"
SHA1 = "a" * 40
API = [
    ("vulns.epss.cve", "rastro.CVE", CVE, "vulns.epss"),
    ("vulns.osv.cve", "rastro.CVE", CVE, "vulns.osv"),
    ("vulns.hashlookup.hash", "rastro.Hash", SHA1, "vulns.hashlookup"),
]
MALFORMED = {
    "html": httpx.Response(200, text="<html>502 Bad Gateway</html>"),
    "truncado": httpx.Response(200, content=b'{"data": [{"cve": "CVE-2021'),
    "vacio": httpx.Response(200, content=b""),
    "null": httpx.Response(200, content=b"null"),
    "numero": httpx.Response(200, content=b"7"),
    "lista": httpx.Response(200, content=b'[1, null, "x"]'),
    "datos_nulos": httpx.Response(200, json={"data": None, "affected": None, "FileName": None}),
    "datos_texto": httpx.Response(200, json={"data": "x", "affected": "y", "FileName": 5}),
    "items_raros": httpx.Response(
        200, json={"data": [None, 1, "x", [], {}], "affected": [None, 1, "x", {}]}
    ),
    "utf8_roto": httpx.Response(200, content=b'{"x": "\xff\xfe"}'),
}


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        yield m


@pytest.mark.parametrize(("tid", "tp", "value", "source"), API)
@pytest.mark.parametrize("status", [429, 402])
async def test_cuota_con_y_sin_retry_after(net, tid, tp, value, source, status):
    """F6b1-13: 429/402 dan QuotaExhausted con la fuente; con Retry-After, su valor; sin él, None
    o un tiempo >= 0; y no se reintenta."""
    net.route().mock(return_value=httpx.Response(status, text="no"))
    _, exc, _ = await attempt(tid, tp, value)
    assert isinstance(exc, QuotaExhausted), f"{type(exc).__name__}: {exc}"
    assert exc.source == source and (exc.retry_after is None or exc.retry_after >= 0)
    assert net.calls.call_count == 1
    net.reset()
    net.route().mock(return_value=httpx.Response(status, headers={"Retry-After": "90"}))
    _, exc, _ = await attempt(tid, tp, value)
    assert isinstance(exc, QuotaExhausted) and exc.source == source and exc.retry_after == 90


@pytest.mark.parametrize("retry", ["abc", "-5", "", "1e999", "Wed, 21 Oct 2099 07:28:00 GMT"])
async def test_retry_after_basura(net, retry):
    """F6b1-13: un Retry-After ilegible no rompe la cuota."""
    net.route().mock(return_value=httpx.Response(429, headers={"Retry-After": retry}))
    _, exc, _ = await attempt("vulns.epss.cve", "rastro.CVE", CVE)
    assert isinstance(exc, QuotaExhausted), f"{type(exc).__name__}: {exc}"
    assert exc.retry_after is None or 0 <= exc.retry_after < float("inf")


@pytest.mark.parametrize(("tid", "tp", "value", "_s"), API)
@pytest.mark.parametrize("name", list(MALFORMED))
async def test_respuesta_rota(net, tid, tp, value, _s, name):
    """F6b1-19/20: HTML, JSON truncado, nulos o tipos cambiados: vacío o error claro, sin
    excepciones internas."""
    net.route().mock(return_value=MALFORMED[name])
    _out, exc, _ = await attempt(tid, tp, value)
    assert not isinstance(exc, BAD), f"{tid}/{name}: {type(exc).__name__}: {exc}"
    if exc is not None:
        assert str(exc).strip()


@pytest.mark.parametrize("status", [500, 502, 503, 504])
async def test_hashlookup_5xx_no_es_desconocido(net, status):
    """F6b1-20: un fallo del servicio no se confunde con «desconocido» ni con «limpio»."""
    net.route().mock(return_value=httpx.Response(status, text="boom"))
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    assert exc is not None and not isinstance(exc, (QuotaExhausted, *BAD)), (out, exc)
    assert "unknown" not in dump(out or [])


# --- EPSS --------------------------------------------------------------------------------------
def _epss(**row):
    base = {"cve": CVE, "epss": "0.97", "percentile": "0.99", "date": "2026-12-21"}
    return {"status": "OK", "status-code": 200, "total": 1, "data": [{**base, **row}]}


async def test_epss_valores(net):
    """F6b1-19: suma puntuación, percentil y fecha."""
    net.route().mock(return_value=jresp(_epss()))
    out, _ = await call("vulns.epss.cve", "rastro.CVE", CVE)
    assert [float(v) for v in props(out, "epss")] == [0.97]
    assert [float(v) for v in props(out, "epss_percentile")] == [0.99]
    assert props(out, "epss_date") == ["2026-12-21"]


@pytest.mark.parametrize(
    "bad", ["NaN", "inf", "-0.1", "1.5", "abc", "", None, [], {}, True, "1e400", "1e9"]
)
async def test_epss_puntuacion_fuera_de_rango(net, bad):
    """F6b1-19: una puntuación no numérica o fuera de 0..1 no se publica como dato."""
    net.route().mock(return_value=jresp(_epss(epss=bad, percentile=bad)))
    out, exc, _ = await attempt("vulns.epss.cve", "rastro.CVE", CVE)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for key in ("epss", "epss_percentile"):
        for v in props(out or [], key):
            f = float(v)
            assert math.isfinite(f) and 0.0 <= f <= 1.0, (key, v)


@pytest.mark.parametrize("data", [[], None, [{}], [{"cve": CVE}]])
async def test_epss_sin_datos_cero_resultados(net, data):
    """F6b1-19: sin datos (lista vacía, nula o sin puntuación) no se inventa nada."""
    net.route().mock(return_value=jresp({"status": "OK", "total": 0, "data": data}))
    out, exc, _ = await attempt("vulns.epss.cve", "rastro.CVE", CVE)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    assert not props(out or [], "epss")


async def test_epss_fila_de_otro_cve(net):
    """F6b1-19: una fila de otro CVE no se atribuye al consultado."""
    net.route().mock(return_value=jresp(_epss(cve="CVE-1999-0001")))
    out, _exc, _ = await attempt("vulns.epss.cve", "rastro.CVE", CVE)
    assert not props(out or [], "epss")


async def test_epss_muchas_filas(net):
    """F6b1-19: 50.000 filas no se cuelgan ni mezclan: se usa la del CVE pedido."""
    rows = [
        {"cve": f"CVE-2000-{i:05d}", "epss": "0.5", "percentile": "0.5", "date": "2026-12-21"}
        for i in range(50000)
    ]
    rows.append({"cve": CVE, "epss": "0.25", "percentile": "0.75", "date": "2026-12-21"})
    net.route().mock(return_value=jresp({"status": "OK", "data": rows}))
    out, _ = await call("vulns.epss.cve", "rastro.CVE", CVE)
    assert [float(v) for v in props(out, "epss")] == [0.25]


# --- OSV ---------------------------------------------------------------------------------------
def _osv(license_="CC-BY-4.0", n_ranges=1, eco="Maven", name="org.apache.logging.log4j:log4j-core"):
    return {
        "id": "GHSA-jfh8-c2jp-5v3q",
        "aliases": [CVE],
        "database_specific": {"license": license_},
        "affected": [
            {
                "package": {"ecosystem": eco, "name": name},
                "ranges": [
                    {"type": "ECOSYSTEM", "events": [{"introduced": str(i)}, {"fixed": f"{i}.1"}]}
                    for i in range(n_ranges)
                ],
            }
        ],
    }


async def test_osv_paquete_y_licencia_por_registro(net):
    """F6b1-12/19: da «ecosistema:nombre» y la licencia del registro: GHSA (CC-BY-4.0) y RUSTSEC
    (CC0-1.0) no comparten licencia."""
    seen = {}
    for osv_id, eco, name, lic in [
        ("GHSA-jfh8-c2jp-5v3q", "Maven", "org.apache.logging.log4j:log4j-core", "CC-BY-4.0"),
        ("RUSTSEC-2021-0001", "crates.io", "smallvec", "CC0-1.0"),
    ]:
        net.reset()
        net.route().mock(return_value=jresp({**_osv(lic, eco=eco, name=name), "id": osv_id}))
        out, ctx = await call("vulns.osv.cve", "rastro.CVE", CVE)
        text = dump(out) + repr(ctx.logs)
        assert out[0].type_id == "rastro.Package" and out[0].value == f"{eco}:{name}"
        assert lic in text, f"{osv_id}: falta la licencia {lic}"
        seen[osv_id] = text
    assert (
        "CC0-1.0" not in seen["GHSA-jfh8-c2jp-5v3q"]
        and "CC-BY-4.0" not in seen["RUSTSEC-2021-0001"]
    )


@pytest.mark.parametrize("n", [20, 21, 500])
async def test_osv_rangos_como_mucho_20(net, n):
    """F6b1-19: ranges lleva como mucho 20 entradas."""
    net.route().mock(return_value=jresp(_osv(n_ranges=n)))
    out, _ = await call("vulns.osv.cve", "rastro.CVE", CVE)
    assert out and all(len(o.properties.get("ranges", [])) <= 20 for o in out)


@pytest.mark.parametrize("status", [404])
async def test_osv_404_cero_resultados_con_aviso(net, status):
    """F6b1-19: el CVE no existe en OSV: 0 resultados y aviso, sin error."""
    net.route().mock(
        return_value=httpx.Response(status, json={"code": 5, "message": "Bug not found"})
    )
    out, ctx = await call("vulns.osv.cve", "rastro.CVE", CVE)
    assert out == [] and any(lvl == "warning" for lvl, _ in ctx.logs), ctx.logs


@pytest.mark.parametrize(
    "affected",
    [
        None,
        [],
        [None],
        [{}],
        [{"package": None}],
        [{"package": {}}],
        [{"package": {"ecosystem": "npm"}}],
        [{"package": {"name": "x"}}],
        [{"package": {"ecosystem": "", "name": ""}}],
        "x",
        5,
        {"a": 1},
    ],
)
async def test_osv_sin_affected_util(net, affected):
    """F6b1-19: sin paquetes utilizables, 0 resultados con aviso y ningún Package a medias."""
    net.route().mock(return_value=jresp({"id": "X", "aliases": [CVE], "affected": affected}))
    out, exc, _ = await attempt("vulns.osv.cve", "rastro.CVE", CVE)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for o in out or []:
        eco, _, name = o.value.partition(":")
        assert eco and name, o.value
    if exc is None:
        assert out == []


async def test_osv_sin_paquetes_avisa_con_nivel_valido(net):
    """F6b1-19: sin paquetes por ecosistema, el aviso usa un nivel del contrato (LogLevel)."""
    net.route().mock(return_value=jresp({"id": "X", "aliases": [CVE], "affected": []}))
    out, ctx = await call("vulns.osv.cve", "rastro.CVE", CVE)
    assert out == [] and ctx.logs
    assert {lvl for lvl, _ in ctx.logs} <= {"debug", "info", "warning", "error"}, ctx.logs
    assert any(lvl == "warning" for lvl, _ in ctx.logs)


async def test_osv_muchos_paquetes_y_nombres_raros(net):
    """F6b1-19: 5.000 paquetes y nombres con Unicode/saltos no rompen el valor
    «ecosistema:nombre»."""
    aff = [{"package": {"ecosystem": "PyPI", "name": f"pkg{i}"}, "ranges": []} for i in range(5000)]
    aff.append({"package": {"ecosystem": "npm", "name": "ñandú\n‮☃"}, "ranges": []})
    net.route().mock(return_value=jresp({"id": "X", "affected": aff}))
    out, exc, _ = await attempt("vulns.osv.cve", "rastro.CVE", CVE)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    assert all("\n" not in o.value and "‮" not in o.value for o in out or [])


# --- hashlookup --------------------------------------------------------------------------------
async def test_hashlookup_404_es_desconocido_nunca_malicioso(net):
    """F6b1-20: un 404 deja hashlookup=unknown, sin error y sin marcar nada como malicioso."""
    net.route().mock(return_value=httpx.Response(404, json={"message": "Non existing SHA-1"}))
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    assert exc is None, f"{type(exc).__name__}: {exc}"
    assert props(out, "hashlookup") == ["unknown"]
    assert "malic" not in dump(out).lower() or "unknown" in dump(out)
    assert not [o for o in out if o.properties.get("malicious") or o.properties.get("trust")]
    assert not [o for o in out if o.type_id == "rastro.File"]


async def test_hashlookup_404_sin_cuerpo(net):
    """F6b1-20: 404 vacío o HTML también es «desconocido»."""
    for resp in (httpx.Response(404), httpx.Response(404, text="<html>nope</html>")):
        net.reset()
        net.route().mock(return_value=resp)
        out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
        assert exc is None and props(out, "hashlookup") == ["unknown"]


async def test_hashlookup_conocido(net):
    """F6b1-20: un hash conocido da File con nombre, producto y trust."""
    body = {
        "FileName": "bash",
        "FileSize": "1234",
        "SHA-1": SHA1.upper(),
        "hashlookup:trust": 95,
        "ProductCode": {"ProductName": "Debian bash", "ProductVersion": "5.1"},
    }
    net.route().mock(return_value=jresp(body))
    out, _ = await call("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    files = [o for o in out if o.type_id == "rastro.File"]
    assert [f.value for f in files] == ["bash"]
    blob = dump(files)
    assert "Debian" in blob and "95" in blob
    assert props(out, "hashlookup") != ["unknown"]


@pytest.mark.parametrize("name", [None, "", "   ", 5, [], {"a": 1}])
async def test_hashlookup_nombre_invalido_no_crea_file_vacio(net, name):
    """F6b1-20: sin FileName utilizable no se crea un File con nombre vacío o «None»."""
    net.route().mock(return_value=jresp({"FileName": name, "hashlookup:trust": 50}))
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    assert all(
        o.value.strip() and o.value != "None" for o in out or [] if o.type_id == "rastro.File"
    )


@pytest.mark.parametrize("trust", ["abc", None, [], {}, -5, 1000, float("nan")])
async def test_hashlookup_trust_absurdo(net, trust):
    """F6b1-20: un trust no numérico o fuera de 0..100 no revienta ni se publica tal cual."""
    net.route().mock(
        return_value=httpx.Response(
            200,
            content=__import__("json").dumps({"FileName": "x", "hashlookup:trust": trust}).encode(),
        )
    )
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for v in props(out or [], "trust"):
        assert isinstance(v, int | float) and 0 <= v <= 100, v


async def test_hashlookup_nombre_enorme(net):
    """F6b1-20: un FileName de 1 MB no llena el grafo: se recorta o se rechaza."""
    net.route().mock(return_value=jresp({"FileName": "x" * 1_000_000, "hashlookup:trust": 50}))
    out, exc, _ = await attempt("vulns.hashlookup.hash", "rastro.Hash", SHA1)
    assert not isinstance(exc, BAD)
    assert all(len(o.value) <= 4096 for o in out or [])
