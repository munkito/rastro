"""Transform `infra.typosquat.domain` con DNS simulado (sin red)."""

import asyncio

import httpx
import pytest
import respx
from infra_tests_helpers import run, run_raw

DOH = "https://cloudflare-dns.com/dns-query"
TID = "infra.typosquat.domain"


def _json(status: int, rtype: int | None = None, *data: str) -> httpx.Response:
    answers = [{"name": "x.", "type": rtype, "TTL": 60, "data": d} for d in data]
    return httpx.Response(200, json={"Status": status, "Answer": answers})


def registered(names: dict[str, tuple[str, str]]) -> object:
    """Simulador: `nombre → (tipo, dato)`; lo demás es NXDOMAIN."""

    def side(request: httpx.Request) -> httpx.Response:
        name, rtype = request.url.params["name"], request.url.params["type"]
        want = names.get(name)
        if want and want[0] == rtype:
            return _json(0, 1 if rtype == "A" else 2, want[1])
        return _json(3)

    return side


@respx.mock
async def test_solo_salen_los_registrados_con_tipo_e_ip() -> None:
    respx.get(DOH).mock(
        side_effect=registered(
            {"jemplo.com": ("A", "192.0.2.5"), "ejemplo.net": ("NS", "ns1.parking.example.")}
        )
    )
    out, ctx = await run_raw(TID, "rastro.Domain", "ejemplo.com")
    by = {e.value: e for e in out}
    assert set(by) == {"jemplo.com", "ejemplo.net"}
    assert by["jemplo.com"].properties == {
        "permutation": "omission",
        "ips": ["192.0.2.5"],
        "ns": [],
    }
    assert by["ejemplo.net"].properties["ns"] == ["ns1.parking.example"]
    assert by["jemplo.com"].link_label == "parecido (omisión)"
    assert by["ejemplo.net"].link_label == "parecido (cambio de TLD)"
    assert ctx.progresses[-1] == (len(ctx.progresses), len(ctx.progresses))
    assert len(ctx.raws) == 1  # una sola procedencia agregada, no 600


@respx.mock
async def test_nada_registrado_da_cero_resultados() -> None:
    respx.get(DOH).mock(side_effect=registered({}))
    out, _ = await run(TID, "rastro.Domain", "ejemplo.com")
    assert out == []


@respx.mock
async def test_300_candidatos_no_pasan_de_10_consultas_a_la_vez() -> None:
    state = {"now": 0, "peak": 0, "calls": 0}

    async def side(request: httpx.Request) -> httpx.Response:
        state["now"] += 1
        state["calls"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.005)
        state["now"] -= 1
        return _json(3)

    respx.get(DOH).mock(side_effect=side)
    await run(TID, "rastro.Domain", "un-dominio-bastante-largo-para-permutar.com")
    assert state["peak"] <= 10 and state["peak"] > 1
    assert state["calls"] >= 600  # A y NS de cada uno de los 300 candidatos


@respx.mock
async def test_limite_de_resultados() -> None:
    respx.get(DOH).mock(
        side_effect=lambda r: _json(0, 1, "192.0.2.9") if r.url.params["type"] == "A" else _json(3)
    )
    out, ctx = await run(TID, "rastro.Domain", "ejemplo.com", limit=7)
    assert len(out) == 7 and any("se muestran 7" in m for _, m in ctx.logs)


@respx.mock
async def test_un_candidato_que_falla_no_tumba_a_los_demas() -> None:
    def side(request: httpx.Request) -> httpx.Response:
        if request.url.params["name"] == "ejmplo.com":
            return _json(2)  # SERVFAIL
        return _json(0, 1, "192.0.2.5") if request.url.params["name"] == "jemplo.com" else _json(3)

    respx.get(DOH).mock(side_effect=side)
    out, ctx = await run(TID, "rastro.Domain", "ejemplo.com")
    assert [v for _, v, _ in out] == ["jemplo.com"]
    assert any(lvl == "warning" for lvl, _ in ctx.logs)


@respx.mock
async def test_resolvedor_caido_da_error_claro() -> None:
    respx.get(DOH).mock(return_value=httpx.Response(503))
    with pytest.raises(Exception, match="resolvedor DNS no respondió"):
        await run(TID, "rastro.Domain", "ejemplo.com")


@respx.mock
async def test_resolvedor_configurable() -> None:
    other = "https://dns.example/resolve"
    route = respx.get(other).mock(side_effect=registered({"jemplo.com": ("A", "192.0.2.5")}))
    out, _ = await run(TID, "rastro.Domain", "ejemplo.com", resolver=other)
    assert [v for _, v, _ in out] == ["jemplo.com"] and route.called


@respx.mock
async def test_dominio_invalido_no_hace_peticiones() -> None:
    route = respx.get(DOH).mock(side_effect=registered({}))
    with pytest.raises(Exception, match="no es un dominio"):
        await run(TID, "rastro.Domain", "no es un dominio")
    assert route.call_count == 0


@respx.mock
async def test_la_procedencia_agregada_lleva_solo_el_origen_del_resolvedor() -> None:
    respx.get(DOH).mock(side_effect=registered({"jemplo.com": ("A", "192.0.2.5")}))
    _, ctx = await run(TID, "rastro.Domain", "ejemplo.com")
    assert ctx.raws[0][1] == "https://cloudflare-dns.com" and len(ctx.raws[0][0]) == 64


PRIVATE = "https://usuario:CLAVE-9f3c@8.8.8.8:8443/dns-query/PERFIL-PRIVADO?token=TOKEN-SECRETO"


@respx.mock
async def test_source_url_del_resolvedor_solo_lleva_esquema_y_host() -> None:
    """F6: el resolvedor del admin puede llevar credenciales o un perfil privado."""
    respx.get(host="8.8.8.8").mock(
        side_effect=registered({"jemplo.com": ("A", "192.0.2.5")})  # type: ignore[arg-type]
    )
    out, ctx = await run_raw(TID, "rastro.Domain", "ejemplo.com", resolver=PRIVATE)
    assert out and {url for _, url in ctx.raws} == {"https://8.8.8.8:8443"}


@respx.mock
async def test_source_url_del_doh_de_cymru_no_lleva_ruta_ni_consulta() -> None:
    respx.get(host="8.8.8.8").mock(
        return_value=httpx.Response(
            200,
            json={
                "Status": 0,
                "Answer": [
                    {
                        "name": "x.",
                        "type": 16,
                        "TTL": 1,
                        "data": '"15169 | 8.8.8.0/24 | US | arin | 1992-12-01"',
                    }
                ],
            },
        )
    )
    _, ctx = await run_raw(
        "infra.cymru.ip_to_as", "rastro.IPv4Address", "8.8.8.8", resolver=PRIVATE
    )
    assert ctx.raws and {url for _, url in ctx.raws} == {"https://8.8.8.8:8443"}
