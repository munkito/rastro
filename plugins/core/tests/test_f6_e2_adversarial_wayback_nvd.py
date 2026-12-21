"""Pruebas adversariales de F6-08 (Wayback) y F6-09 (NVD).

Escritas contra REQUIREMENTS.md y docs/fuentes.md, sin ver la implementación.
"""

# ruff: noqa: RUF001

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx
from core_tests_helpers import spec
from f6_e2_helpers import flat, invoke, values_of

WAYBACK = "core.wayback.domain_to_urls"
NVD = "core.nvd.cve"
KEY = "fake-test-key-nvd"


def test_flags_de_actividad() -> None:
    """F6-01: Wayback y NVD son pasivos; NVD admite clave opcional y no la exige."""
    assert spec(WAYBACK).active is False and spec(NVD).active is False
    assert spec(NVD).optional_api_key == "nvd" and not spec(NVD).requires_api_key


# ---------- Wayback ----------

CDX = {
    "original": "https://ejemplo.com/a",
    "timestamp": "20200101000000",
    "statuscode": "200",
    "mimetype": "text/html",
}


def cdx_route(rows: list[Any], *, header: bool = True) -> respx.Route:
    """Responde a la consulta CDX con el formato y las columnas que el cliente pida (`fl`)."""

    def handler(request: httpx.Request) -> httpx.Response:
        fl = request.url.params.get("fl")
        cols = fl.split(",") if fl else list(CDX)
        if request.url.params.get("output") == "json":
            table: list[Any] = [cols] if header else []
            for r in rows:
                table.append([r.get(c, "") for c in cols] if isinstance(r, dict) else r)
            return httpx.Response(200, json=table)
        lines = [" ".join(str(r.get(c, "-")) for c in cols) for r in rows if isinstance(r, dict)]
        return httpx.Response(200, text="\n".join(lines))

    return respx.route(host="web.archive.org").mock(side_effect=handler)


@respx.mock
@pytest.mark.parametrize("body", [b"", b"\n", b"[]", b"   \n  "])
async def test_wayback_cuerpo_vacio_da_cero_resultados(body: bytes) -> None:
    """F6-08: sin capturas (cuerpo vacío) son 0 resultados, no un error."""
    respx.route(host="web.archive.org").mock(return_value=httpx.Response(200, content=body))
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is None and out == []


@respx.mock
async def test_wayback_solo_cabecera() -> None:
    cdx_route([])
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is None and out == []


@respx.mock
async def test_wayback_urls_archivadas_con_etiqueta_y_sin_repetir() -> None:
    cdx_route(
        [
            CDX,
            CDX,
            {**CDX, "timestamp": "20210101000000"},
            {**CDX, "original": "https://ejemplo.com/b", "statuscode": "404"},
        ]
    )
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is None
    assert values_of(out, "rastro.URL") == ["https://ejemplo.com/a", "https://ejemplo.com/b"]
    assert all(o.link_label == "archivada" for o in out)
    props = [v for o in out for v in flat(o.properties)]
    assert "20200101000000" in props or "2020-01-01" in " ".join(map(str, props))
    assert "text/html" in props


@respx.mock
async def test_wayback_filas_malformadas_se_saltan() -> None:
    """Filas cortas, nulas, con tipos raros o sin URL no rompen ni dan resultados vacíos."""
    cdx_route(
        [
            CDX,
            ["solo-una"],
            [],
            [None, None, None, None],
            {**CDX, "original": ""},
            "texto suelto",
            42,
            {**CDX, "original": "https://ejemplo.com/ok2"},
        ]
    )
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is None
    urls = values_of(out, "rastro.URL")
    assert "https://ejemplo.com/a" in urls and "https://ejemplo.com/ok2" in urls
    assert "" not in urls and None not in urls


@respx.mock
@pytest.mark.parametrize("body", [b"<html>no json</html>", b'{"a":1}', b"\xff\xfe\x00", b"[[1,2"])
async def test_wayback_cuerpo_basura_no_se_cuelga(body: bytes) -> None:
    """Cuerpo no CDX: o error claro o 0 resultados; nunca una URL inventada."""
    respx.route(host="web.archive.org").mock(return_value=httpx.Response(200, content=body))
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is not None or out == []


@respx.mock
async def test_wayback_limite() -> None:
    cdx_route([{**CDX, "original": f"https://ejemplo.com/p{i}"} for i in range(100)])
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com", limit=7)
    assert exc is None and len(out) <= 7 and out


@respx.mock
@pytest.mark.parametrize("status", [429, 500, 502, 503])
async def test_wayback_errores_http_son_error(status: int) -> None:
    respx.route(host="web.archive.org").mock(return_value=httpx.Response(status))
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert exc is not None and out == []


@respx.mock
@pytest.mark.parametrize(
    ("dom", "needle"),
    [
        ("EJEMPLO.Com", "ejemplo.com"),
        ("ejemplo.com.", "ejemplo.com"),
        ("xn--bcher-kva.example", "xn--bcher-kva.example"),
    ],
)
async def test_wayback_dominio_en_mayusculas_o_idn(dom: str, needle: str) -> None:
    """El dominio se consulta en minúsculas, sin punto final y los IDN en punycode o UTF-8."""
    route = cdx_route([CDX])
    out, _, exc = await invoke(WAYBACK, "rastro.Domain", dom)
    assert exc is None and out
    sent = str(route.calls.last.request.url).lower()
    assert needle in sent
    assert not needle.endswith(".") and f"{needle}." not in sent.replace(f"{needle}.&", "")


@respx.mock
async def test_wayback_una_sola_peticion_sin_credenciales() -> None:
    route = cdx_route([CDX])
    _, ctx, _ = await invoke(WAYBACK, "rastro.Domain", "ejemplo.com")
    assert route.call_count == 1
    assert "authorization" not in route.calls.last.request.headers
    assert ctx.api_key is None


# ---------- NVD ----------


def vuln(cve_id: str = "CVE-2024-3094", **cve: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": cve_id,
        "published": "2024-03-29T17:15:21.150",
        "lastModified": "2024-04-10T10:00:00.000",
        "descriptions": [
            {"lang": "es", "value": "Texto en español"},
            {"lang": "en", "value": "English text of the flaw"},
        ],
    }
    return {"cve": {**base, **cve}}


def nvd_route(*vulns: dict[str, Any], status: int = 200) -> respx.Route:
    return respx.route(host="services.nvd.nist.gov").mock(
        return_value=httpx.Response(status, json={"vulnerabilities": list(vulns)})
    )


def metric(version: str, score: float, sev: str = "HIGH") -> list[dict[str, Any]]:
    return [
        {
            "cvssData": {
                "version": version,
                "baseScore": score,
                "baseSeverity": sev,
                "vectorString": f"CVSS:{version}/AV:N",
            }
        }
    ]


async def nvd(value: str = "CVE-2024-3094", **kw: Any) -> Any:
    return await invoke(NVD, "rastro.CVE", value, **kw)


@respx.mock
async def test_nvd_enriquece_la_propia_entrada_y_prefiere_cvss_4() -> None:
    nvd_route(
        vuln(
            metrics={
                "cvssMetricV2": metric("2.0", 5.0, "MEDIUM"),
                "cvssMetricV31": metric("3.1", 8.1),
                "cvssMetricV40": metric("4.0", 9.3, "CRITICAL"),
            }
        )
    )
    out, _, exc = await nvd()
    assert exc is None and [(o.type_id, o.value) for o in out] == [("rastro.CVE", "CVE-2024-3094")]
    props = flat(out[0].properties)
    assert 9.3 in props and 8.1 not in props and 5.0 not in props
    assert "English text of the flaw" in props and "Texto en español" not in props
    assert any("CVSS:4.0" in str(p) for p in props)


@respx.mock
@pytest.mark.parametrize(
    ("metrics", "score", "ausentes"),
    [
        ({"cvssMetricV31": metric("3.1", 8.1), "cvssMetricV2": metric("2.0", 5.0)}, 8.1, [5.0]),
        ({"cvssMetricV30": metric("3.0", 7.5), "cvssMetricV2": metric("2.0", 5.0)}, 7.5, [5.0]),
        ({"cvssMetricV2": metric("2.0", 5.0)}, 5.0, []),
        (
            {"cvssMetricV40": [], "cvssMetricV31": metric("3.1", 6.6)},
            6.6,
            [],
        ),
    ],
)
async def test_nvd_preferencia_de_version(
    metrics: dict[str, Any], score: float, ausentes: list[float]
) -> None:
    nvd_route(vuln(metrics=metrics))
    out, _, exc = await nvd()
    assert exc is None and len(out) == 1
    props = flat(out[0].properties)
    assert score in props and not any(a in props for a in ausentes)


@respx.mock
@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"metrics": {}},
        {"metrics": {"cvssMetricV31": []}},
        {"metrics": {"cvssMetricV31": [{}]}},
        {"metrics": {"cvssMetricV31": [{"cvssData": {}}]}},
        {"metrics": {"cvssMetricV31": [{"cvssData": {"baseScore": None}}]}},
        {"metrics": None, "descriptions": [], "weaknesses": None, "configurations": None},
        {"descriptions": [{"lang": "es", "value": "solo español"}]},
        {"weaknesses": [{"description": []}, {}], "configurations": [{"nodes": [{}]}, {}]},
    ],
)
async def test_nvd_metricas_ausentes_o_parciales_no_rompen(extra: dict[str, Any]) -> None:
    nvd_route(vuln(**extra))
    out, _, exc = await nvd()
    assert exc is None
    assert len(out) <= 1 and all(o.value == "CVE-2024-3094" for o in out)


@respx.mock
async def test_nvd_cwe_y_hasta_20_cpe() -> None:
    cpes = [
        {"criteria": f"cpe:2.3:a:vendor:prod:{i}:*:*:*:*:*:*:*", "vulnerable": True}
        for i in range(35)
    ]
    nvd_route(
        vuln(
            weaknesses=[{"description": [{"lang": "en", "value": "CWE-79"}]}],
            configurations=[{"nodes": [{"cpeMatch": cpes[:20]}, {"cpeMatch": cpes[20:]}]}],
            metrics={"cvssMetricV31": metric("3.1", 8.1)},
        )
    )
    out, _, exc = await nvd()
    assert exc is None
    props = flat(out[0].properties)
    assert "CWE-79" in props
    joined = " ".join(str(p) for p in props)
    assert joined.count("cpe:2.3:") == 20


@respx.mock
async def test_nvd_cpe_repetidos_no_ocupan_cupo() -> None:
    same = {"criteria": "cpe:2.3:a:v:p:1:*:*:*:*:*:*:*", "vulnerable": True}
    nvd_route(vuln(configurations=[{"nodes": [{"cpeMatch": [same] * 30}]}]))
    out, _, _ = await nvd()
    joined = " ".join(str(p) for p in flat(out[0].properties))
    assert joined.count("cpe:2.3:a:v:p:1") == 1


@respx.mock
async def test_nvd_id_en_minusculas_se_normaliza_o_se_rechaza_sin_peticion() -> None:
    route = nvd_route(vuln())
    out, _, exc = await nvd("cve-2024-3094")
    if exc is None:
        assert route.call_count == 1
        assert route.calls.last.request.url.params["cveId"] == "CVE-2024-3094"
        assert [o.value for o in out] == ["CVE-2024-3094"]
    else:
        assert route.call_count == 0 and "cve" in str(exc).lower()


@respx.mock
@pytest.mark.parametrize(
    "bad",
    [
        "",
        "foo",
        "CVE-24-1",
        "CVE-2024-123",
        "CVE-2024-",
        "CVE-2024-3094; DROP",
        "CVE-2024-3094&apiKey=x",
        "CVE-2024-3094\n",
        "../etc/passwd",
        "CVE-2024-3094 CVE-2024-3095",
        "2024-3094",
        "CVE-２０２４-3094",
    ],
)
async def test_nvd_id_invalido_da_error_sin_peticion(bad: str) -> None:
    route = nvd_route(vuln())
    out, _, exc = await nvd(bad)
    assert exc is not None and out == []
    assert route.call_count == 0


@respx.mock
async def test_nvd_cve_inexistente_da_cero_resultados() -> None:
    nvd_route()
    out, _, exc = await nvd()
    assert exc is None and out == []


@respx.mock
async def test_nvd_respuesta_sin_clave_vulnerabilities() -> None:
    respx.route(host="services.nvd.nist.gov").mock(return_value=httpx.Response(200, json={}))
    out, _, exc = await nvd()
    assert exc is None and out == []


@respx.mock
async def test_nvd_cabecera_apikey_solo_con_clave() -> None:
    route = nvd_route(vuln())
    await nvd()
    assert "apikey" not in {k.lower() for k in route.calls.last.request.headers}
    s = spec(NVD)
    async with httpx.AsyncClient() as http:
        from rastro_sdk import InEntity
        from rastro_sdk.testing import FakeContext

        ctx = FakeContext(limit=10, api_key=KEY, settings=s.settings_defaults(), http=http)
        await s.func(InEntity("rastro.CVE", "CVE-2024-3094", {}, "e1"), ctx)
    req = route.calls.last.request
    assert req.headers["apiKey"] == KEY
    assert KEY not in str(req.url)
    assert all(KEY not in msg for _, msg in ctx.logs)
    assert all(KEY not in url for _, url in ctx.raws)


@respx.mock
@pytest.mark.parametrize("status", [403, 404, 429, 503])
async def test_nvd_errores_http_son_error_o_vacio_sin_filtrar_clave(status: int) -> None:
    respx.route(host="services.nvd.nist.gov").mock(
        return_value=httpx.Response(status, text=f"denegado para apiKey {KEY}")
    )
    s = spec(NVD)
    async with httpx.AsyncClient() as http:
        from rastro_sdk import InEntity
        from rastro_sdk.testing import FakeContext

        ctx = FakeContext(limit=10, api_key=KEY, settings=s.settings_defaults(), http=http)
        try:
            out = await s.func(InEntity("rastro.CVE", "CVE-2024-3094", {}, "e1"), ctx)
            err = ""
        except Exception as e:
            out, err = [], str(e)
    assert out == [] and (status == 404 or err)
    assert KEY not in err and all(KEY not in m for _, m in ctx.logs)


@respx.mock
async def test_nvd_una_peticion_y_json_roto() -> None:
    route = respx.route(host="services.nvd.nist.gov").mock(
        return_value=httpx.Response(200, content=b"{no es json")
    )
    out, _, exc = await nvd()
    assert route.call_count == 1 and (exc is not None or out == [])
    assert json.dumps({}) == "{}"
