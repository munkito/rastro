"""NVD (CVE API 2.0) y Wayback Machine (CDX) con respuestas grabadas, sin red."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import httpx
import pytest
import respx
from core_tests_helpers import spec

from rastro_sdk import InEntity
from rastro_sdk.testing import FakeContext

if TYPE_CHECKING:
    from core_tests_helpers import Run

NVD = "https://services.nvd.nist.gov/rest/json/cves/2.0"
CDX = "https://web.archive.org/cdx/search/cdx"


async def execute(
    tid: str, type_id: str, value: str, *, limit: int = 12, api_key: str | None = None
) -> tuple[list[Any], FakeContext]:
    """Como `run`, pero devuelve las entidades completas (con propiedades)."""
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=limit, api_key=api_key, http=http)
        out = await spec(tid).func(InEntity(type_id, value, {}, "e1"), ctx)
    return out, ctx


def cvss(version: str, score: float, severity: str, vector: str) -> dict[str, Any]:
    return {
        "source": "nvd@nist.gov",
        "type": "Primary",
        "cvssData": {
            "version": version,
            "vectorString": vector,
            "baseScore": score,
            "baseSeverity": severity,
        },
    }


def cve_body(**cve: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "CVE-2021-44228",
        "vulnStatus": "Analyzed",
        "published": "2021-12-10T10:15:09.143",
        "lastModified": "2025-10-27T16:15:10.087",
        "descriptions": [
            {"lang": "es", "value": "Ejecución remota de código"},
            {"lang": "en", "value": "Apache Log4j2 JNDI features do not protect"},
        ],
        "metrics": {
            "cvssMetricV31": [
                cvss("3.1", 10.0, "CRITICAL", "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:C/C:H/I:H/A:H")
            ],
            "cvssMetricV2": [cvss("2.0", 9.3, "HIGH", "AV:N/AC:M/Au:N/C:C/I:C/A:C")],
        },
        "weaknesses": [
            {
                "description": [
                    {"lang": "en", "value": "CWE-502"},
                    {"lang": "en", "value": "CWE-20"},
                ]
            },
            {"description": [{"lang": "en", "value": "CWE-502"}]},
        ],
        "configurations": [
            {
                "nodes": [
                    {
                        "operator": "OR",
                        "cpeMatch": [
                            {
                                "vulnerable": True,
                                "criteria": "cpe:2.3:a:apache:log4j:2.0:*:*:*:*:*:*:*",
                            },
                            {
                                "vulnerable": False,
                                "criteria": "cpe:2.3:o:linux:linux_kernel:-:*:*:*:*:*:*:*",
                            },
                        ],
                    }
                ]
            }
        ],
    }
    base.update(cve)
    return {
        "resultsPerPage": 1,
        "startIndex": 0,
        "totalResults": 1,
        "vulnerabilities": [{"cve": base}],
    }


@respx.mock
async def test_nvd_ficha_completa_y_misma_entidad() -> None:
    route = respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body()))
    out, ctx = await execute("core.nvd.cve", "rastro.CVE", " cve-2021-44228 ")
    assert route.calls.last.request.url.params["cveId"] == "CVE-2021-44228"
    assert len(out) == 1
    e = out[0]
    assert (e.type_id, e.value) == ("rastro.CVE", "CVE-2021-44228")
    p = e.properties
    assert p["description"].startswith("Apache Log4j2")
    assert (p["cvss_score"], p["cvss_severity"], p["cvss_version"]) == (10.0, "CRITICAL", "3.1")
    assert p["cvss"] == 10.0 and p["summary"] == p["description"]
    assert p["cvss_vector"].startswith("CVSS:3.1/")
    assert p["published"] == "2021-12-10T10:15:09.143"
    assert p["last_modified"] == "2025-10-27T16:15:10.087"
    assert p["cwe"] == "CWE-502, CWE-20"
    assert p["cpe"] == "cpe:2.3:a:apache:log4j:2.0:*:*:*:*:*:*:*"
    assert p["vuln_status"] == "Analyzed"
    assert len(ctx.raws) == 1 and ctx.raws[0][1].startswith(NVD)


@respx.mock
async def test_nvd_prefiere_v40_sobre_v31() -> None:
    metrics = {
        "cvssMetricV31": [cvss("3.1", 7.5, "HIGH", "CVSS:3.1/x")],
        "cvssMetricV40": [cvss("4.0", 9.3, "CRITICAL", "CVSS:4.0/y")],
    }
    respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body(metrics=metrics)))
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert out[0].properties["cvss_version"] == "4.0"
    assert out[0].properties["cvss_score"] == 9.3


@pytest.mark.parametrize(
    ("key", "version"),
    [("cvssMetricV30", "3.0"), ("cvssMetricV2", "2.0")],
)
@respx.mock
async def test_nvd_cae_a_v30_y_v2(key: str, version: str) -> None:
    metrics = {key: [cvss(version, 5.0, "MEDIUM", "v")]}
    respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body(metrics=metrics)))
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert out[0].properties["cvss_version"] == version


@respx.mock
async def test_nvd_v2_con_severidad_en_la_metrica_y_sin_cvss() -> None:
    entry = {
        "type": "Primary",
        "baseSeverity": "HIGH",
        "cvssData": {"version": "2.0", "baseScore": 7.1},
    }
    respx.get(NVD).mock(
        return_value=httpx.Response(200, json=cve_body(metrics={"cvssMetricV2": [entry]}))
    )
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert out[0].properties["cvss_severity"] == "HIGH"
    respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body(metrics={})))
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert "cvss_score" not in out[0].properties


@respx.mock
async def test_nvd_cpe_tope_de_20_y_nodos_anidados() -> None:
    matches = [
        {"vulnerable": True, "criteria": f"cpe:2.3:a:v:p:{i}:*:*:*:*:*:*:*"} for i in range(30)
    ]
    cfg = [{"nodes": [{"operator": "AND", "children": [{"cpeMatch": matches}]}]}]
    respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body(configurations=cfg)))
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert len(out[0].properties["cpe"].split(", ")) == 20


@respx.mock
async def test_nvd_con_y_sin_clave() -> None:
    route = respx.get(NVD).mock(return_value=httpx.Response(200, json=cve_body()))
    await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")
    assert "apikey" not in route.calls.last.request.headers
    await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228", api_key="k-123")
    assert route.calls.last.request.headers["apiKey"] == "k-123"


@pytest.mark.parametrize("bad", ["", "CVE-21-1", "CVE-2021-123", "log4shell", "CVE-2021-1234; x"])
async def test_nvd_id_invalido_sin_peticion(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(NVD)
        with pytest.raises(Exception, match="CVE"):
            await execute("core.nvd.cve", "rastro.CVE", bad)
        assert not route.called


@respx.mock
async def test_nvd_no_encontrada_y_respuesta_rara() -> None:
    respx.get(NVD).mock(return_value=httpx.Response(200, json={"vulnerabilities": []}))
    out, ctx = await execute("core.nvd.cve", "rastro.CVE", "CVE-2099-0001")
    assert out == [] and ctx.logs[0][0] == "info"
    respx.get(NVD).mock(return_value=httpx.Response(200, json=["no", "es", "dict"]))
    out, _ = await execute("core.nvd.cve", "rastro.CVE", "CVE-2099-0001")
    assert out == []


@pytest.mark.parametrize("status", [404, 403, 500])
@respx.mock
async def test_nvd_error_http(status: int) -> None:
    respx.get(NVD).mock(return_value=httpx.Response(status))
    with pytest.raises(Exception, match=str(status)):
        await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")


@respx.mock
async def test_nvd_cuerpo_no_json() -> None:
    respx.get(NVD).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await execute("core.nvd.cve", "rastro.CVE", "CVE-2021-44228")


def test_nvd_declaracion() -> None:
    s = spec("core.nvd.cve")
    assert (s.active, s.personal_data, s.optional_api_key) == (False, False, "nvd")
    assert (s.rate_limit, s.cache_ttl, s.source) == ("10/m", 604800, "NVD (NIST)")


HEADER = ["original", "timestamp", "statuscode", "mimetype"]


def cdx(*rows: list[str]) -> list[list[str]]:
    return [HEADER, *rows]


@respx.mock
async def test_wayback_urls_con_propiedades_y_parametros(run: Run) -> None:
    route = respx.get(CDX).mock(
        return_value=httpx.Response(
            200,
            json=cdx(
                ["http://ejemplo.com:80/", "20010203040506", "200", "text/html"],
                ["https://ejemplo.com/admin/login.php", "20230115120000", "302", "text/html"],
            ),
        )
    )
    out, ctx = await execute("core.wayback.domain_to_urls", "rastro.Domain", "Ejemplo.COM.")
    q = route.calls.last.request.url.params
    assert q["url"] == "ejemplo.com/*" and q["output"] == "json"
    assert q["fl"] == "original,timestamp,statuscode,mimetype"
    assert q["collapse"] == "urlkey" and q["limit"] == "12"
    assert [(e.type_id, e.link_label) for e in out] == [("rastro.URL", "archivada")] * 2
    assert out[0].properties == {
        "first_seen": "2001-02-03",
        "status_code": "200",
        "mime_type": "text/html",
    }
    assert out[1].value == "https://ejemplo.com/admin/login.php"
    assert out[1].properties["status_code"] == "302"
    assert len(ctx.raws) == 1 and ctx.raws[0][1].startswith(CDX)
    res, _ = await run("core.wayback.domain_to_urls", "rastro.Domain", "ejemplo.com")
    assert len(res) == 2


@respx.mock
async def test_wayback_dedupe_limite_y_filas_rotas() -> None:
    rows = [
        ["https://a.es/1", "20200101000000", "200", "text/html"],
        ["https://a.es/1", "20210101000000", "200", "text/html"],
        ["no es url", "20200101000000", "200", "text/html"],
        ["https://a.es/corta"],
        ["https://a.es/2", "x", "-", "-"],
        ["https://a.es/3", "20200101000000", "404", "warc/revisit"],
    ]
    route = respx.get(CDX).mock(return_value=httpx.Response(200, json=cdx(*rows)))
    out, _ = await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es", limit=2)
    assert route.calls.last.request.url.params["limit"] == "2"
    assert [e.value for e in out] == ["https://a.es/1", "https://a.es/2"]
    assert out[1].properties == {}
    out, _ = await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")
    assert [e.value for e in out] == ["https://a.es/1", "https://a.es/2", "https://a.es/3"]
    assert "mime_type" not in out[2].properties


@pytest.mark.parametrize("body", [[], [HEADER], {"error": 1}])
@respx.mock
async def test_wayback_vacio(body: Any) -> None:
    respx.get(CDX).mock(return_value=httpx.Response(200, json=body))
    out, ctx = await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")
    assert out == []
    assert ctx.logs or body == [HEADER]


@respx.mock
async def test_wayback_cuerpo_vacio_es_sin_resultados() -> None:
    respx.get(CDX).mock(return_value=httpx.Response(200, content=b""))
    out, ctx = await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")
    assert out == [] and len(ctx.raws) == 1


@respx.mock
async def test_wayback_cuerpo_no_json() -> None:
    respx.get(CDX).mock(return_value=httpx.Response(200, text="<html>"))
    with pytest.raises(Exception, match="JSON"):
        await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")


@pytest.mark.parametrize("bad", ["", "sin punto", "a.es/ruta", "http://a.es", "a b.es"])
async def test_wayback_dominio_invalido(bad: str) -> None:
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(CDX)
        with pytest.raises(Exception, match="dominio"):
            await execute("core.wayback.domain_to_urls", "rastro.Domain", bad)
        assert not route.called


@pytest.mark.parametrize("status", [429, 500, 503])
@respx.mock
async def test_wayback_error_http(status: int) -> None:
    respx.get(CDX).mock(return_value=httpx.Response(status))
    with pytest.raises(Exception, match=str(status)):
        await execute("core.wayback.domain_to_urls", "rastro.Domain", "a.es")


def test_wayback_declaracion() -> None:
    s = spec("core.wayback.domain_to_urls")
    assert (s.active, s.personal_data, s.optional_api_key) == (False, False, None)
    assert (s.rate_limit, s.cache_ttl) == ("20/m", 604800)
    assert s.source == "Wayback Machine (Internet Archive)"
