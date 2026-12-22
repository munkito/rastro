"""Adversarial (F6b1-13, F6b1-14, F6b1-15, F6b1-18): cuotas 429/402 y respuestas ajenas rotas."""

import ipaddress

import httpx
import pytest
import respx
from infra_adv_support import BAD, attempt, call, doh, dump, jresp, link_props

from rastro_sdk.errors import QuotaExhausted

# (transform, tipo de entrada, valor, fuente esperada en QuotaExhausted.source)
API = [
    ("infra.mnemonic.dns_history", "rastro.DNSName", "example.com", "infra.mnemonic"),
    ("infra.mnemonic.ip_history", "rastro.IPv4Address", "203.0.113.7", "infra.mnemonic"),
    ("infra.peeringdb.as_network", "rastro.AS", "AS15169", "infra.peeringdb"),
    ("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7", "infra.leakix"),
    ("infra.leakix.domain", "rastro.Domain", "example.com", "infra.leakix"),
    ("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7", "infra.greynoise"),
]
MALFORMED = {
    "html": httpx.Response(200, text="<html><body>Bad gateway</body></html>"),
    "truncado": httpx.Response(200, content=b'{"data": [{"answer": "1.2.3'),
    "vacio": httpx.Response(200, content=b""),
    "null": httpx.Response(200, content=b"null"),
    "numero": httpx.Response(200, content=b"42"),
    "cadena": httpx.Response(200, content=b'"hola"'),
    "lista_vacia": httpx.Response(200, content=b"[]"),
    "lista_de_nulos": httpx.Response(200, content=b'[null, 1, "x", [], {}]'),
    "datos_nulos": httpx.Response(200, json={"data": None, "answer": None, "Services": None}),
    "datos_texto": httpx.Response(200, json={"data": "texto", "Services": "x", "noise": "y"}),
    "items_nulos": httpx.Response(200, json={"data": [None, 1, "x", [], {"a": None}]}),
    "utf8_roto": httpx.Response(200, content=b'{"data": "\xff\xfe"}'),
}


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        yield m


@pytest.mark.parametrize(("tid", "tp", "value", "source"), API)
@pytest.mark.parametrize("status", [429, 402])
async def test_cuota_sin_retry_after(net, tid, tp, value, source, status):
    """F6b1-13: un 429/402 sin tiempo da QuotaExhausted con la fuente; retry_after es None o, en
    las fuentes con cuota diaria, como mucho el resto del día UTC."""
    net.route().mock(return_value=httpx.Response(status, text="slow down"))
    _out, exc, _ = await attempt(tid, tp, value)
    assert isinstance(exc, QuotaExhausted), f"{type(exc).__name__}: {exc}"
    assert exc.source == source
    assert exc.retry_after is None or 0 <= exc.retry_after <= 86400
    assert net.calls.call_count == 1, "una cuota agotada no se reintenta"


@pytest.mark.parametrize(("tid", "tp", "value", "source"), API)
async def test_429_con_retry_after(net, tid, tp, value, source):
    """F6b1-13: «Retry-After: 37» llega como retry_after == 37."""
    net.route().mock(return_value=httpx.Response(429, headers={"Retry-After": "37"}))
    _, exc, _ = await attempt(tid, tp, value)
    assert isinstance(exc, QuotaExhausted)
    assert exc.source == source and exc.retry_after == 37


@pytest.mark.parametrize(
    "retry", ["abc", "-5", "", "1e999", "Wed, 21 Oct 2099 07:28:00 GMT", "99999999999999999999"]
)
async def test_retry_after_basura(net, retry):
    """F6b1-13: un Retry-After ilegible no rompe: QuotaExhausted con None o con un tiempo >= 0."""
    net.route().mock(return_value=httpx.Response(429, headers={"Retry-After": retry}))
    _, exc, _ = await attempt("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7")
    assert isinstance(exc, QuotaExhausted), f"{type(exc).__name__}: {exc}"
    assert exc.retry_after is None or 0 <= exc.retry_after < float("inf")


@pytest.mark.parametrize("tid", ["infra.mnemonic.dns_history", "infra.mnemonic.ip_history"])
async def test_mnemonic_402_milisegundos(net, tid):
    """F6b1-14/13: el 402 de mnemonic da retry_after en segundos desde
    millisUntilResourcesAvailable."""
    body = {
        "responseCode": 402,
        "millisUntilResourcesAvailable": 12000,
        "messages": [{"message": "limit", "millisUntilResourcesAvailable": 12000}],
    }
    net.route().mock(return_value=httpx.Response(402, json=body))
    tp, val = (
        ("rastro.DNSName", "example.com") if "dns" in tid else ("rastro.IPv4Address", "8.8.8.8")
    )
    _, exc, _ = await attempt(tid, tp, val)
    assert isinstance(exc, QuotaExhausted)
    assert exc.source == "infra.mnemonic" and exc.retry_after == 12


@pytest.mark.parametrize("millis", ["abc", -1, None, 1e30, [1], {"a": 1}])
async def test_mnemonic_402_milisegundos_basura(net, millis):
    """F6b1-14: millisUntilResourcesAvailable raro: QuotaExhausted igualmente, nunca TypeError."""
    body = {"responseCode": 402, "messages": [{"millisUntilResourcesAvailable": millis}]}
    net.route().mock(return_value=httpx.Response(402, json=body))
    _, exc, _ = await attempt("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert isinstance(exc, QuotaExhausted), f"{type(exc).__name__}: {exc}"
    assert exc.retry_after is None or exc.retry_after >= 0


@pytest.mark.parametrize(("tid", "tp", "value", "_s"), API)
@pytest.mark.parametrize("name", list(MALFORMED))
async def test_respuesta_rota_no_filtra_excepciones(net, tid, tp, value, _s, name):
    """F6b1-14/15/18: HTML, JSON truncado, nulos o tipos cambiados: salida vacía o error claro."""
    net.route().mock(return_value=MALFORMED[name])
    _out, exc, _ = await attempt(tid, tp, value)
    assert not isinstance(exc, BAD), f"{tid}/{name}: {type(exc).__name__}: {exc}"
    if exc is not None:
        assert str(exc).strip()


@pytest.mark.parametrize("status", [500, 502, 503, 504, 403, 401])
@pytest.mark.parametrize(("tid", "tp", "value", "_s"), API)
async def test_errores_http_no_son_cuota_ni_datos(net, tid, tp, value, _s, status):
    """F6b1-13: un 5xx/401/403 no es cuota (no QuotaExhausted) ni «sin datos» silencioso."""
    net.route().mock(return_value=httpx.Response(status, text="boom"))
    _out, exc, _ = await attempt(tid, tp, value)
    assert not isinstance(exc, (QuotaExhausted, *BAD))
    assert exc is not None, (
        f"{tid}: un HTTP {status} no puede dar una lista vacía como si fuera válido"
    )


async def test_mnemonic_aviso_parcial(net):
    """F6b1-14: partialResult avisa (log warning) y no tumba los resultados."""
    body = {
        "responseCode": 200,
        "partialResult": True,
        "metaData": {"partialResult": True},
        "data": [
            {
                "query": "example.com",
                "answer": "93.184.216.34",
                "rrtype": "a",
                "firstSeenTimestamp": 0,
                "lastSeenTimestamp": 0,
            }
        ],
    }
    net.route().mock(return_value=jresp(body))
    _out, ctx = await call("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert any(lvl == "warning" for lvl, _ in ctx.logs), ctx.logs


async def test_mnemonic_fechas_a_cero_no_son_1970(net):
    """F6b1-14: sin clave las fechas vienen a 0; no se publican como «1970-01-01»."""
    body = {
        "responseCode": 200,
        "data": [
            {
                "query": "example.com",
                "answer": "93.184.216.34",
                "rrtype": "a",
                "firstSeenTimestamp": 0,
                "lastSeenTimestamp": 0,
            }
        ],
    }
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert out and "1970" not in dump(out)


@pytest.mark.parametrize("ts", [-1, 10**20, "x", None, 1e308, 253402300800000])
async def test_mnemonic_marcas_de_tiempo_absurdas(net, ts):
    """F6b1-14: una marca de tiempo fuera de rango no revienta con OverflowError/OSError."""
    body = {
        "responseCode": 200,
        "data": [
            {
                "query": "example.com",
                "answer": "93.184.216.34",
                "rrtype": "a",
                "firstSeenTimestamp": ts,
                "lastSeenTimestamp": ts,
            }
        ],
    }
    net.route().mock(return_value=jresp(body))
    _, exc, _ = await attempt("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"


async def test_mnemonic_no_inventa_ips_invalidas(net):
    """F6b1-14: una respuesta «A» con basura no genera una entidad IPv4/IPv6 inválida."""
    rows = [
        {
            "query": "example.com",
            "answer": a,
            "rrtype": t,
            "firstSeenTimestamp": 1,
            "lastSeenTimestamp": 2,
        }
        for a, t in [
            ("999.1.1.1", "a"),
            ("not-an-ip", "a"),
            ("1.2.3", "a"),
            ("zz::1", "aaaa"),
            ("", "a"),
            ("93.184.216.34", "a"),
            ("2001:db8::1", "aaaa"),
        ]
    ]
    net.route().mock(return_value=jresp({"responseCode": 200, "data": rows}))
    out, exc, _ = await attempt("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert not isinstance(exc, BAD)
    for o in out or []:
        if o.type_id.endswith(("IPv4Address", "IPv6Address")):
            ipaddress.ip_address(o.value)


async def test_mnemonic_tipo_de_registro_en_el_enlace(net):
    """F6b1-14: el tipo de registro viaja en el enlace (rrtype) y fechas válidas se conservan."""
    body = {
        "responseCode": 200,
        "data": [
            {
                "query": "example.com",
                "answer": "93.184.216.34",
                "rrtype": "a",
                "firstSeenTimestamp": 1331217106000,
                "lastSeenTimestamp": 1536246202000,
            }
        ],
    }
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert [o.value for o in out] == ["93.184.216.34"]
    blob = (out[0].link_label + link_props(out)).lower()
    assert "a" in blob and ("2012" in blob and "2018" in blob), blob


async def test_mnemonic_array_enorme(net):
    """F6b1-14: 20.000 filas no multiplican la salida ni se cuelgan."""
    rows = [
        {
            "query": "example.com",
            "answer": f"10.{i // 65536 % 256}.{i // 256 % 256}.{i % 256}",
            "rrtype": "a",
            "firstSeenTimestamp": 1,
            "lastSeenTimestamp": 2,
        }
        for i in range(20000)
    ]
    net.route().mock(return_value=jresp({"responseCode": 200, "data": rows}))
    out, _ctx = await call("infra.mnemonic.dns_history", "rastro.DNSName", "example.com")
    assert len(out) <= 20000


# --- Team Cymru por DoH ------------------------------------------------------------------------
TXT_MALOS = [
    "",
    "basura",
    "|||",
    " | | | | ",
    "AS | x",
    "15169",
    "15169 | 8.8.8.0/24",
    "abc | 8.8.8.0/24 | US | arin | 1992-12-01",
    "-1 | 8.8.8.0/24 | US | arin | x",
    "99999999999 | 8.8.8.0/24 | US | arin | 1992-12-01",
]


@pytest.mark.parametrize("txt", TXT_MALOS)
async def test_cymru_txt_mal_formado_da_error_claro(net, txt):
    """F6b1-15: un TXT que no es «ASN | prefijo | país | registro | fecha» da un error claro."""
    net.route().mock(return_value=jresp(doh("x", 16, f'"{txt}"')))
    out, exc, _ = await attempt("infra.cymru.ip_to_as", "rastro.IPv4Address", "8.8.8.8")
    assert exc is not None and not isinstance(exc, (*BAD, QuotaExhausted)), (out, exc)
    assert str(exc).strip()


@pytest.mark.parametrize(
    "txt", ["", "basura", "|||", "15169", "x | y", "abc | US | arin | 2000-03-30 | GOOGLE"]
)
async def test_cymru_as_info_txt_mal_formado(net, txt):
    """F6b1-15: lo mismo para AS → nombre: error claro, no AttributeError ni IndexError."""
    net.route().mock(return_value=jresp(doh("x", 16, f'"{txt}"')))
    out, exc, _ = await attempt("infra.cymru.as_info", "rastro.AS", "AS15169")
    assert exc is not None and not isinstance(exc, (*BAD, QuotaExhausted)), (out, exc)


async def test_cymru_origen_multiple(net):
    """F6b1-15: un prefijo con varios AS de origen no revienta ni inventa un AS «15169 23456»."""
    net.route().mock(
        return_value=jresp(doh("x", 16, '"15169 23456 | 8.8.8.0/24 | US | arin | 1992-12-01"'))
    )
    out, exc, _ = await attempt("infra.cymru.ip_to_as", "rastro.IPv4Address", "8.8.8.8")
    assert not isinstance(exc, BAD)
    for o in out or []:
        assert " " not in o.value, o.value


async def test_cymru_nxdomain_es_cero_resultados(net):
    """F6b1-15: una IP sin AS (NXDOMAIN) da 0 resultados, no error."""
    net.route().mock(return_value=jresp({"Status": 3}))
    out, _ctx = await call("infra.cymru.ip_to_as", "rastro.IPv4Address", "10.0.0.1")
    assert out == []


@pytest.mark.parametrize(
    "ip",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "192.168.1.1",
        "0.0.0.0",  # noqa: S104
        "255.255.255.255",
        "::1",
        "fe80::1",
        "fc00::1",
    ],
)
async def test_cymru_ips_privadas_o_reservadas(net, ip):
    """F6b1-15: IP privada/reservada: 0 resultados sin error interno (no se inventa un AS)."""
    net.route().mock(return_value=jresp({"Status": 3}))
    tp = "rastro.IPv6Address" if ":" in ip else "rastro.IPv4Address"
    out, exc, _ = await attempt("infra.cymru.ip_to_as", tp, ip)
    assert not isinstance(exc, BAD)
    assert not out
