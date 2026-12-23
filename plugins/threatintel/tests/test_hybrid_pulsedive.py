"""Hybrid Analysis y Pulsedive: solo consulta, clave fuera de la URL registrada y estados."""

import httpx
import pytest
import respx
from threatintel_tests_helpers import KEY, MD5, SHA256, blob, run

HA = f"https://hybrid-analysis.com/api/v2/overview/{SHA256}"
PD = "https://pulsedive.com/api/info.php"


@respx.mock
async def test_hybrid_maps_verdict_and_family_with_user_agent() -> None:
    submit = respx.post(
        url__regex=r"https://hybrid-analysis\.com/api/v2/(submit|quick-scan).*"
    ).mock(return_value=httpx.Response(200, json={}))
    r = respx.get(HA).mock(
        return_value=httpx.Response(
            200,
            json={
                "verdict": "malicious",
                "threat_score": 120,
                "multiscan_result": 55,
                "vx_family": "Emotet",
                "type": "PE32 executable",
                "size": 1000,
                "tags": ["a", {"x": 1}],
            },
        )
    )
    out, ctx = await run("threatintel.hybrid.hash", "rastro.SHA256Hash", SHA256.upper())
    req = r.calls.last.request
    assert req.headers["api-key"] == KEY and req.headers["User-Agent"] == "Falcon Sandbox"
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.SHA256Hash", SHA256.upper()),
        ("rastro.Malware", "Emotet"),
    ]
    props = out[0].properties
    assert props["ha_verdict"] == "malicious" and props["ha_av_detect"] == 55
    assert "ha_threat_score" not in props  # 120 queda fuera del rango 0 a 100
    assert props["ha_tags"] == ["a"]
    assert submit.call_count == 0 and KEY not in blob(out, ctx)


@respx.mock
async def test_hybrid_404_is_no_data() -> None:
    respx.get(HA).mock(return_value=httpx.Response(404, json={"message": "not found"}))
    out, _ = await run("threatintel.hybrid.hash", "rastro.Hash", SHA256)
    assert out == []


@pytest.mark.parametrize("value", [MD5, "c" * 40])
async def test_hybrid_only_sha256(value: str) -> None:
    with pytest.raises(Exception, match="solo se consulta por SHA-256"):
        await run("threatintel.hybrid.hash", "rastro.Hash", value)


@respx.mock
async def test_pulsedive_key_in_query_but_not_in_raw_url() -> None:
    r = respx.get(PD).mock(
        return_value=httpx.Response(
            200,
            json={
                "indicator": "malo.example",
                "risk": "critical",
                "stamp_seen": "2026-12-01 10:00:00",
                "riskfactors": [{"description": "listado en feed"}, {"x": 1}],
                "feeds": [{"name": "Feed A"}, {"name": None}],
                "threats": [
                    {"name": "Emotet", "category": "botnet", "risk": "high"},
                    {"name": "emotet", "category": "botnet"},
                    {"name": "APT28", "category": "APT"},
                    {"name": "Phish kit", "category": "phishing"},
                    {"name": "", "category": "malware"},
                    "x",
                ],
            },
        )
    )
    out, ctx = await run("threatintel.pulsedive.indicator", "rastro.Domain", "malo.example")
    req = r.calls.last.request
    assert req.url.params["key"] == KEY and req.url.params["indicator"] == "malo.example"
    assert ctx.raws[0][1] == f"{PD}?indicator=malo.example"
    assert [(o.type_id, o.value) for o in out] == [
        ("rastro.Domain", "malo.example"),
        ("rastro.Malware", "Emotet"),
        ("rastro.ThreatActor", "APT28"),
    ]
    assert out[0].properties["pulsedive_risk"] == "critical"
    assert out[0].properties["pulsedive_feeds"] == ["Feed A"]
    assert out[0].properties["pulsedive_risk_factors"] == ["listado en feed"]
    assert KEY not in blob(out, ctx)


@respx.mock
async def test_pulsedive_url_indicator_is_encoded_in_raw_url() -> None:
    respx.get(PD).mock(return_value=httpx.Response(200, json={"indicator": "x", "risk": "none"}))
    _, ctx = await run("threatintel.pulsedive.indicator", "rastro.URL", "http://a.example/p?k=1")
    assert ctx.raws[0][1] == f"{PD}?indicator=http%3A%2F%2Fa.example%2Fp%3Fk%3D1"


@respx.mock
@pytest.mark.parametrize(
    ("response", "expect"),
    [
        (httpx.Response(404, json={"error": "Indicator not found."}), None),
        (httpx.Response(200, json={"error": "Indicator not found."}), None),
        (httpx.Response(200, json={"error": f"Invalid API key {KEY}"}), "rechazada"),
        (httpx.Response(200, json={"error": f"otra cosa {KEY}"}), "devolvió un error"),
    ],
)
async def test_pulsedive_errors(response: httpx.Response, expect: str | None) -> None:
    respx.get(PD).mock(return_value=response)
    if expect is None:
        out, _ = await run("threatintel.pulsedive.indicator", "rastro.Domain", "x.example")
        assert out == []
        return
    with pytest.raises(Exception, match=expect) as exc:
        await run("threatintel.pulsedive.indicator", "rastro.Domain", "x.example")
    assert KEY not in str(exc.value)
