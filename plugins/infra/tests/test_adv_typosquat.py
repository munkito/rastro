"""Adversarial (F6b1-17): typosquatting: tope de 300, nunca el propio dominio, 10 a la vez."""

import asyncio
import re

import httpx
import pytest
import respx
from infra_adv_support import BAD, attempt, call, doh, jresp

LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")


def _qname(request: httpx.Request) -> str:
    return request.url.params.get("name", "").rstrip(".").lower()


def _qtype(request: httpx.Request) -> str:
    return request.url.params.get("type", "").upper()


class Resolver:
    """DoH falso: registra qué se consulta y cuántas consultas hay a la vez."""

    def __init__(self, registered=lambda n: True, delay: float = 0.0) -> None:
        self.registered, self.delay = registered, delay
        self.names: list[str] = []
        self.inflight = self.peak = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.inflight += 1
        self.peak = max(self.peak, self.inflight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            name, rtype = _qname(request), _qtype(request)
            self.names.append(name)
            if rtype in ("A", "1") and self.registered(name):
                return jresp(doh(name, 1, "203.0.113.9"))
            return jresp({"Status": 3})
        finally:
            self.inflight -= 1


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        yield m


async def _run(net, domain, resolver=None, tp="rastro.Domain"):
    r = resolver or Resolver()
    net.route().mock(side_effect=r)
    out, _ctx = await call("infra.typosquat.domain", tp, domain)
    return out, r


async def test_tope_300_sin_duplicados_ni_el_propio(net):
    """F6b1-17: como mucho 300 candidatos, sin duplicados y sin el dominio de entrada."""
    out, r = await _run(net, "abcdefghijklmnopqrstuvwxyz.com")
    values = [o.value for o in out]
    assert 0 < len(values) <= 300
    assert len(set(values)) == len(values)
    assert "abcdefghijklmnopqrstuvwxyz.com" not in values
    assert len({n for n in r.names}) <= 300 + 1


@pytest.mark.parametrize(
    "domain",
    [
        "example.com.",
        "EXAMPLE.COM",
        "Example.Com.",
        "xn--bcher-kva.example",
        "bücher.example",
        "a.co",
        "ab.es",
    ],
)
async def test_nunca_el_propio_dominio(net, domain):
    """F6b1-17: ni con punto final, mayúsculas, IDN o punycode sale el dominio de entrada."""
    out, exc, _ = await attempt("infra.typosquat.domain", "rastro.Domain", domain)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    own = domain.lower().rstrip(".").encode("idna").decode()
    assert own not in {o.value.rstrip(".").lower() for o in out or []}


async def test_resultado_en_punycode_y_forma_valida(net):
    """F6b1-17: todos los candidatos son ASCII (punycode), en minúscula, con etiquetas de 1 a 63
    y como mucho 253 caracteres; incluso con una etiqueta de entrada de 63."""
    for domain in ("bücher.example", "a" * 63 + ".com", "x" * 60 + ".co.uk"):
        net.reset()
        net.route().mock(side_effect=Resolver())
        out, exc, _ = await attempt("infra.typosquat.domain", "rastro.Domain", domain)
        assert not isinstance(exc, BAD), f"{domain}: {type(exc).__name__}: {exc}"
        for o in out or []:
            v = o.value
            assert v.isascii() and v == v.lower() and len(v) <= 253, v
            assert all(LABEL.match(p) for p in v.split(".")), v


async def test_tecnicas_basicas_presentes(net):
    """F6b1-17: omisión, transposición y cambio de TLD están entre los candidatos de example.com."""
    out, _ = await _run(net, "example.com")
    values = {o.value for o in out}
    assert "exmple.com" in values  # omisión
    assert "exmaple.com" in values  # transposición
    assert any(v.startswith("example.") and v != "example.com" for v in values)  # TLD
    perms = {str(o.properties.get("permutation", "")) for o in out}
    assert "" not in perms and len(perms) >= 4, perms


async def test_solo_los_registrados(net):
    """F6b1-17: solo salen los que existen (A o NS); NXDOMAIN no."""
    r = Resolver(registered=lambda n: n.startswith("ex") and "a" in n)
    out, r = await _run(net, "example.com", r)
    values = {o.value for o in out}
    assert values and all(v.startswith("ex") and "a" in v for v in values)


async def test_registrado_solo_por_ns(net):
    """F6b1-17: un candidato con NS pero sin A cuenta como registrado."""

    def handler(request):
        name, rtype = _qname(request), _qtype(request)
        if name == "exmple.com" and rtype in ("NS", "2"):
            return jresp(doh(name, 2, "ns1.parking.example."))
        return jresp({"Status": 3})

    net.route().mock(side_effect=handler)
    out, _ = await call("infra.typosquat.domain", "rastro.Domain", "example.com")
    assert [o.value for o in out] == ["exmple.com"]


async def test_concurrencia_maxima_10(net):
    """F6b1-17: nunca más de 10 consultas DoH a la vez."""
    _out, r = await _run(net, "abcdefghijklmnopqrst.com", Resolver(delay=0.01))
    assert 1 <= r.peak <= 10, r.peak


async def test_concurrencia_con_dominio_corto(net):
    """F6b1-17: lo mismo con un dominio corto (muchos TLD y pocas letras)."""
    _out, r = await _run(net, "a.es", Resolver(delay=0.005))
    assert r.peak <= 10, r.peak


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>nope</html>"),
        httpx.Response(200, content=b'{"Status": 0, "Answer": [{"data"'),
        httpx.Response(200, json={"Status": 0, "Answer": None}),
        httpx.Response(200, json={"Status": 0, "Answer": [None, 1, {"type": "x"}]}),
        httpx.Response(200, json=[]),
        httpx.Response(200, json=None),
        httpx.Response(500, text="boom"),
        httpx.Response(429, text="slow"),
    ],
    ids=["html", "truncado", "answer_nulo", "answer_raro", "lista", "null", "500", "429"],
)
async def test_doh_roto_no_filtra_excepciones(net, answer):
    """F6b1-17: un DoH que contesta basura da resultado vacío o un error claro."""
    net.route().mock(return_value=answer)
    out, exc, _ = await attempt("infra.typosquat.domain", "rastro.Domain", "example.com")
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    if exc is None:
        assert out == []


async def test_servfail_no_cuenta_como_registrado(net):
    """F6b1-17: un SERVFAIL (Status 2) o REFUSED sin respuestas no hace «registrado» a nadie."""
    net.route().mock(return_value=jresp({"Status": 2}))
    out, _exc, _ = await attempt("infra.typosquat.domain", "rastro.Domain", "example.com")
    assert not out


async def test_dominio_de_una_etiqueta(net):
    """F6b1-17: «com» o «localhost» no son dominios con permutaciones: error o vacío, sin
    colgarse."""
    for d in ("com", "localhost", "co.uk"):
        net.reset()
        net.route().mock(side_effect=Resolver())
        out, exc, _ = await attempt("infra.typosquat.domain", "rastro.Domain", d)
        assert not isinstance(exc, BAD), f"{d}: {type(exc).__name__}"
        assert len(out or []) <= 300
