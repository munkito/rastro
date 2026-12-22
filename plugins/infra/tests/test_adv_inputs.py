"""Adversarial (F6b1-14, F6b1-15, F6b1-17, F6b1-18): entradas límite y mal formadas de infra.

Una entrada inválida debe dar un error claro y 0 peticiones; una entrada rara pero válida debe
salir normalizada, nunca colarse tal cual en la URL o en la consulta DNS.
"""

import httpx
import pytest
import respx
from infra_adv_support import BAD, attempt, jresp

BAD_IPV4 = [
    "",
    " ",
    "256.1.1.1",
    "1.2.3",
    "1.2.3.4.5",
    "1.2.3.4/24",
    "1.2.3.4:80",
    "0x7f.0.0.1",
    "127.1",
    "1.2.3.-4",
    "\uff11.\uff12.\uff13.\uff14",
    "1.2.3.4?x=1",
    "1.2.3.4#a",
    "a.b.c.d",
    "999999999999",
]
BAD_IPV6 = [
    ":::",
    "1::2::3",
    "::g",
    "fe80::1%eth0",
    "12345::1",
    "[::1]",
    "::1/128",
    "1:2:3:4:5:6:7:8:9",
]
IPV4_TRANSFORMS = [
    "infra.mnemonic.ip_history",
    "infra.cymru.ip_to_as",
    "infra.greynoise.ip",
    "infra.leakix.host",
]
BAD_NAMES = [
    "",
    " ",
    "a..b",
    "-bad.com",
    "bad-.com",
    "exa mple.com",
    "example.com/../x",
    "example.com?limit=1000",
    "example.com#x",
    "user@example.com",
    "example.com:80",
    "http://example.com",
    "a" * 64 + ".com",
    "a." * 127 + "com",  # 256 caracteres
    ("a" * 63 + ".") * 3 + "b" * 62,  # 254 caracteres
]
NAME_TRANSFORMS = [
    ("infra.mnemonic.dns_history", "rastro.DNSName"),
    ("infra.typosquat.domain", "rastro.Domain"),
    ("infra.leakix.domain", "rastro.Domain"),
]


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        m.route().mock(return_value=httpx.Response(200, json={"Status": 3}))
        yield m


async def _rejected(net, tid, tp, value):
    out, exc, _ = await attempt(tid, tp, value)
    assert not isinstance(exc, BAD), f"{tid}({value!r}) filtró {type(exc).__name__}: {exc}"
    assert net.calls.call_count == 0, f"{tid}({value!r}) hizo una petición con una entrada inválida"
    assert exc is not None or out == [], f"{tid}({value!r}) dio resultados"
    if exc is not None:
        assert str(exc).strip(), "el error debe decir algo"


@pytest.mark.parametrize(
    ("tid", "tp", "value"),
    [
        ("infra.mnemonic.ip_history", "rastro.IPv4Address", "1.2.3.4\n"),
        ("infra.cymru.ip_to_as", "rastro.IPv4Address", "1.2.3.4\n"),
        ("infra.mnemonic.dns_history", "rastro.DNSName", "example.com\n"),
        ("infra.cymru.as_info", "rastro.AS", "AS15169\n"),
        ("infra.greynoise.ip", "rastro.IPv4Address", " 1.2.3.4 "),
    ],
)
async def test_espacios_y_saltos_no_viajan(net, tid, tp, value):
    """F6b1-14/15/18: un salto de línea o espacio sobrante se recorta o se rechaza; nunca llega
    a la URL o a la consulta DNS (inyección de cabeceras o de líneas)."""
    _out, exc, _ = await attempt(tid, tp, value)
    assert not isinstance(exc, BAD)
    for call in net.calls:
        raw = str(call.request.url) + str(call.request.url.params)
        assert "%0A" not in raw.upper() and "\n" not in raw and "%20" not in raw


@pytest.mark.parametrize("tid", IPV4_TRANSFORMS)
@pytest.mark.parametrize("value", BAD_IPV4)
async def test_ipv4_invalida_sin_peticion(net, tid, value):
    """F6b1-15/18: una IPv4 mal formada da error y 0 peticiones."""
    await _rejected(net, tid, "rastro.IPv4Address", value)


@pytest.mark.parametrize("tid", ["infra.mnemonic.ip_history", "infra.cymru.ip_to_as"])
@pytest.mark.parametrize("value", BAD_IPV6)
async def test_ipv6_invalida_sin_peticion(net, tid, value):
    """F6b1-15: una IPv6 mal formada da error y 0 peticiones."""
    await _rejected(net, tid, "rastro.IPv6Address", value)


@pytest.mark.parametrize(("tid", "tp"), NAME_TRANSFORMS)
@pytest.mark.parametrize("value", BAD_NAMES)
async def test_nombre_invalido_sin_peticion(net, tid, tp, value):
    """F6b1-14/17: un nombre de dominio inválido (largo, espacios, separadores) no hace
    peticiones."""
    await _rejected(net, tid, tp, value)


@pytest.mark.parametrize(
    "value", ["AS", "ASx", "AS-1", "AS 15169", "AS4294967296", "", "AS1.5", "AS99999999999"]
)
@pytest.mark.parametrize("tid", ["infra.cymru.as_info", "infra.peeringdb.as_network"])
async def test_as_invalido_sin_peticion(net, tid, value):
    """F6b1-15: un AS fuera de 0..4294967295 o con forma rara da error sin petición."""
    await _rejected(net, tid, "rastro.AS", value)


@pytest.mark.parametrize("tid", ["infra.cymru.as_info", "infra.peeringdb.as_network"])
@pytest.mark.parametrize("value", ["AS0", "AS4294967295", "AS1", "as15169", "15169"])
async def test_as_limite_no_filtra_excepciones(net, tid, value):
    """F6b1-15: AS 0, 4294967295, minúsculas o sin prefijo: resultado o error claro, sin números
    fuera de rango en la consulta."""
    net.reset()
    net.route().mock(return_value=jresp({"data": []}))
    _out, exc, _ = await attempt(tid, "rastro.AS", value)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for call in net.calls:
        assert "4294967296" not in str(call.request.url)


@pytest.mark.parametrize("value", ["01.2.3.4", "8.8.8.08", "008.008.008.008", "001.002.003.004"])
async def test_ipv4_ceros_a_la_izquierda(net, value):
    """F6b1-15: «01.2.3.4» es ambigua (octal en algunos sistemas): se rechaza o se normaliza, pero
    la consulta DNS no lleva los ceros crudos."""
    _out, exc, _ = await attempt("infra.cymru.ip_to_as", "rastro.IPv4Address", value)
    assert not isinstance(exc, BAD)
    for call in net.calls:
        label = call.request.url.params.get("name", "").split(".origin")[0]
        assert not any(len(p) > 1 and p.startswith("0") for p in label.split(".")), label


@pytest.mark.parametrize("value", ["::ffff:8.8.8.8", "::ffff:808:808", "0:0:0:0:0:ffff:808:808"])
async def test_ipv6_mapeada_a_ipv4(net, value):
    """F6b1-15: una IPv6 mapeada de IPv4 no puede acabar en una consulta con basura: o se trata
    como IPv6 (origin6) o como su IPv4 (origin), sin errores internos."""
    _out, exc, _ = await attempt("infra.cymru.ip_to_as", "rastro.IPv6Address", value)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for call in net.calls:
        name = call.request.url.params.get("name", "")
        assert name.endswith((".origin.asn.cymru.com", ".origin6.asn.cymru.com")), name


async def test_cymru_ipv4_consulta_invertida(net):
    """F6b1-15: la consulta DNS de una IPv4 va con los octetos invertidos en
    origin.asn.cymru.com."""
    net.reset()
    net.route().mock(return_value=jresp({"Status": 3}))
    await attempt("infra.cymru.ip_to_as", "rastro.IPv4Address", "8.8.4.1")
    names = [c.request.url.params.get("name", "") for c in net.calls]
    assert "1.4.8.8.origin.asn.cymru.com" in [n.rstrip(".") for n in names], names


async def test_cymru_ipv6_nibbles(net):
    """F6b1-15: una IPv6 se consulta en origin6 con los 32 nibbles invertidos."""
    net.reset()
    net.route().mock(return_value=jresp({"Status": 3}))
    await attempt("infra.cymru.ip_to_as", "rastro.IPv6Address", "2001:db8::1")
    names = [c.request.url.params.get("name", "").rstrip(".") for c in net.calls]
    want = ".".join(reversed("20010db8000000000000000000000001")) + ".origin6.asn.cymru.com"
    assert want in names, names


@pytest.mark.parametrize(
    "value", ["example.com.", "EXAMPLE.COM", "bücher.example", "xn--bcher-kva.example", "例え.jp"]
)
async def test_mnemonic_nombres_normalizados(net, value):
    """F6b1-14: punto final, mayúsculas e IDN llegan a la API en minúscula y punycode, sin punto
    (nada de %C3%BC en la ruta)."""
    net.reset()
    net.route().mock(return_value=jresp({"responseCode": 200, "data": []}))
    _out, exc, _ = await attempt("infra.mnemonic.dns_history", "rastro.DNSName", value)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for call in net.calls:
        path = call.request.url.path
        assert path == path.lower() and path.isascii() and "%" not in path, path
        assert not path.endswith("."), path


async def test_mnemonic_253_caracteres_es_valido(net):
    """F6b1-14: un nombre de exactamente 253 caracteres es válido y se consulta."""
    net.reset()
    net.route().mock(return_value=jresp({"responseCode": 200, "data": []}))
    name = ".".join(["a" * 63] * 3 + ["d" * 61])
    assert len(name) == 253
    _out, exc, _ = await attempt("infra.mnemonic.dns_history", "rastro.DNSName", name)
    assert exc is None and net.calls.call_count == 1
