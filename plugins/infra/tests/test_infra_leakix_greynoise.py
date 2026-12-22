"""Transforms de LeakIX y GreyNoise con respuestas grabadas."""

import json

import httpx
import pytest
import respx
from infra_tests_helpers import run, run_raw

from rastro_sdk.errors import QuotaExhausted

LEAKIX = "https://leakix.net"
GREY = "https://api.greynoise.io/v3/community"
SECRET = "hunter2-SUPERSECRETO"

HOST = {
    "Services": [
        {
            "event_type": "service",
            "port": "443",
            "protocol": "https",
            "transport": ["tcp"],
            "ip": "203.0.113.10",
            "summary": f"banner con password={SECRET}",
            "service": {"credentials": {"username": "root", "password": SECRET}},
        },
        {"port": "22", "protocol": "ssh", "transport": ["tcp"], "summary": "OpenSSH_9.6"},
        {"port": "443", "protocol": "", "transport": ["tcp"]},
        {"port": "53", "protocol": "dns", "transport": ["udp"]},
        {"port": "abc"},
        {"port": "70000"},
    ],
    "Leaks": [
        {
            "event_type": "leak",
            "event_source": "GitConfigHttpPlugin",
            "time": "2026-11-02T10:00:00.5Z",
            "summary": f"[core] url=https://user:{SECRET}@git.example/x.git",
            "leak": {
                "severity": "high",
                "dataset": {"rows": 12, "files": 3, "size": 1024},
                "credentials": [{"user": "admin", "password": SECRET}],
            },
        },
        {"event_source": "EnvFilePlugin", "time": "2026-10-20T08:00:00Z", "summary": SECRET},
        {"event_source": "EnvFilePlugin", "time": "2026-10-20T09:00:00Z"},
        {"event_source": "", "time": "2026-10-01T00:00:00Z"},
        {"event_source": "SinFecha", "time": "ayer"},
    ],
}


def everything(out: list[object]) -> str:
    return json.dumps([vars(e) for e in out], default=str)


@respx.mock
async def test_host_puertos_por_servicio_y_solo_tipo_y_fecha_de_fuga() -> None:
    route = respx.get(f"{LEAKIX}/host/203.0.113.10").mock(
        return_value=httpx.Response(200, json=HOST)
    )
    out, ctx = await run_raw("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10", limit=50)
    ports = [(e.value, e.properties) for e in out if e.type_id == "rastro.Port"]
    assert ports == [
        ("22", {"number": 22, "protocol": "tcp", "service": "ssh"}),
        ("53", {"number": 53, "protocol": "udp", "service": "dns"}),
        ("443", {"number": 443, "protocol": "tcp", "service": "https"}),
    ]
    own = [e for e in out if e.type_id == "rastro.IPv4Address"]
    assert own[0].properties == {
        "leaks": [
            {"type": "GitConfigHttpPlugin", "date": "2026-11-02"},
            {"type": "EnvFilePlugin", "date": "2026-10-20"},
        ]
    }
    assert route.calls.last.request.headers["accept"] == "application/json"
    assert any("30 días" in m for _, m in ctx.logs)


@respx.mock
async def test_credenciales_y_muestras_de_la_respuesta_no_salen_en_ninguna_parte() -> None:
    respx.get(f"{LEAKIX}/host/203.0.113.10").mock(return_value=httpx.Response(200, json=HOST))
    respx.get(f"{LEAKIX}/domain/ejemplo.com").mock(return_value=httpx.Response(200, json=HOST))
    for tid, typ, val in (
        ("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10"),
        ("infra.leakix.domain", "rastro.Domain", "Ejemplo.com"),
    ):
        out, ctx = await run_raw(tid, typ, val, limit=50)
        blob = everything(out) + json.dumps(ctx.logs)
        assert SECRET not in blob and "password" not in blob.lower() and "banner" not in blob
        assert "OpenSSH" not in blob and "git.example" not in blob


@respx.mock
async def test_domain_usa_la_ruta_de_dominio() -> None:
    route = respx.get(f"{LEAKIX}/domain/ejemplo.com").mock(
        return_value=httpx.Response(200, json=HOST)
    )
    out, _ = await run("infra.leakix.domain", "rastro.Domain", "ejemplo.com", limit=50)
    assert route.called and ("rastro.Domain", "ejemplo.com", "") in out


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404),
        httpx.Response(200, json={"Services": None, "Leaks": None}),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"Services": "x", "Leaks": [1, None]}),
    ],
)
async def test_vacias_y_campos_inesperados_dan_cero(response: httpx.Response) -> None:
    respx.get(f"{LEAKIX}/host/203.0.113.10").mock(return_value=response)
    out, _ = await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    assert out == []


@respx.mock
async def test_429_y_402_dan_source_quota() -> None:
    respx.get(f"{LEAKIX}/host/203.0.113.10").mock(
        return_value=httpx.Response(429, headers={"x-limited-for": "1.5s"})
    )
    respx.get(f"{LEAKIX}/host/203.0.113.11").mock(return_value=httpx.Response(402))
    with pytest.raises(QuotaExhausted) as one:
        await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    with pytest.raises(QuotaExhausted) as two:
        await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.11")
    assert one.value.source == "infra.leakix" and one.value.retry_after == 1.5
    assert two.value.retry_after is None


@respx.mock
async def test_json_roto_500_y_entradas_invalidas() -> None:
    route = respx.get(url__startswith=LEAKIX).mock(return_value=httpx.Response(200, text="{x"))
    with pytest.raises(Exception, match="no devolvió JSON válido"):
        await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    route.mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="respondió 500"):
        await run("infra.leakix.host", "rastro.IPv4Address", "203.0.113.10")
    route.reset()
    with pytest.raises(Exception, match="no es una IPv4"):
        await run("infra.leakix.host", "rastro.IPv4Address", "2001:db8::1")
    with pytest.raises(Exception, match="no es un dominio"):
        await run("infra.leakix.domain", "rastro.Domain", "a/b")
    assert route.call_count == 0


# --- GreyNoise ---


@respx.mock
async def test_greynoise_propiedades() -> None:
    respx.get(f"{GREY}/198.51.100.7").mock(
        return_value=httpx.Response(
            200,
            json={
                "ip": "198.51.100.7",
                "noise": True,
                "riot": False,
                "classification": "malicious",
                "name": "unknown",
                "link": "https://viz.greynoise.io/ip/198.51.100.7",
                "last_seen": "2026-12-20",
                "message": "Success",
            },
        )
    )
    out, ctx = await run_raw("infra.greynoise.ip", "rastro.IPv4Address", "198.51.100.7")
    assert [(e.type_id, e.value) for e in out] == [("rastro.IPv4Address", "198.51.100.7")]
    assert out[0].properties == {
        "noise": True,
        "riot": False,
        "classification": "malicious",
        "name": "unknown",
        "last_seen": "2026-12-20",
    }
    assert len(ctx.raws) == 1


@respx.mock
async def test_greynoise_404_es_no_observada_y_no_error() -> None:
    respx.get(f"{GREY}/192.0.2.1").mock(
        return_value=httpx.Response(
            404,
            json={"ip": "192.0.2.1", "noise": False, "riot": False, "message": "IP not observed"},
        )
    )
    out, _ = await run_raw("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    assert out[0].properties == {"noise": False, "riot": False}


@respx.mock
async def test_greynoise_valores_inesperados_se_descartan() -> None:
    respx.get(f"{GREY}/192.0.2.1").mock(
        return_value=httpx.Response(
            200,
            json={
                "noise": "yes",
                "riot": 1,
                "classification": "<script>",
                "name": 5,
                "last_seen": {},
            },
        )
    )
    out, _ = await run_raw("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    assert out[0].properties == {"noise": False, "riot": False}


@respx.mock
async def test_greynoise_429_con_y_sin_retry_after() -> None:
    respx.get(f"{GREY}/192.0.2.1").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "90"})
    )
    respx.get(f"{GREY}/192.0.2.2").mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted) as one:
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    with pytest.raises(QuotaExhausted) as two:
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.2")
    assert one.value.source == "infra.greynoise" and one.value.retry_after == 90.0
    assert 0 < (two.value.retry_after or 0) <= 86400  # hasta el fin del día UTC


@respx.mock
async def test_greynoise_errores_y_entrada_invalida() -> None:
    route = respx.get(url__startswith=GREY).mock(return_value=httpx.Response(401))
    with pytest.raises(Exception, match="rechazó"):
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    route.mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="respondió 500"):
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    route.mock(return_value=httpx.Response(200, text="no json"))
    with pytest.raises(Exception, match="JSON válido"):
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    route.mock(return_value=httpx.Response(200, json=[1]))
    with pytest.raises(Exception, match="inesperada"):
        await run("infra.greynoise.ip", "rastro.IPv4Address", "192.0.2.1")
    route.reset()
    with pytest.raises(Exception, match="no es una IPv4"):
        await run("infra.greynoise.ip", "rastro.IPv4Address", "x")
    assert route.call_count == 0
