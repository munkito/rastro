"""Adversariales a ciegas de `contacts` (F6b3-07, F6b3-08, F6b3-10; minimización de D2)."""
# ruff: noqa: E501

import asyncio
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx

from rastro_sdk import InEntity
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
H_DOM, H_VER = "contacts.hunter.domain", "contacts.hunter.verify"
VDNS, WXML = "contacts.viewdns.reverse_whois", "contacts.whoisxml.reverse_whois"
ALL = [H_DOM, H_VER, VDNS, WXML]
KEY = "KEYCANARY-5b21e8d0"
BIDI = set("‪‫‬‭‮⁦⁧⁨⁩‎‏؜")
UNCONTROLLED = (TypeError, AttributeError, KeyError, IndexError, AssertionError, RecursionError)
EMAIL_RE = re.compile(r"^[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+$")
DOMAIN_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}$")
_SPECS: dict[str, Any] = {}


def spec(tid: str) -> Any:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    return _SPECS[tid]


@dataclass
class Res:
    out: list[Any]
    exc: Exception | None
    ctx: FakeContext
    reqs: list[httpx.Request]

    def blob(self) -> str:
        return "\n".join(
            [
                repr(self.out),
                repr(self.ctx.logs),
                repr(self.ctx.raws),
                repr(self.exc),
                str(self.exc),
            ]
        )


def J(obj: Any, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=obj, headers=headers)


async def run(tid, typ, value, handler, *, key=KEY, limit=12) -> Res:
    s = spec(tid)
    reqs: list[httpx.Request] = []

    def side(request: httpx.Request) -> httpx.Response:
        reqs.append(request)
        return handler(request)

    out: list[Any] = []
    exc: Exception | None = None
    with respx.mock(assert_all_called=False) as r:
        r.route().mock(side_effect=side)
        async with httpx.AsyncClient() as http:
            ctx = FakeContext(limit=limit, settings=s.settings_defaults(), api_key=key, http=http)
            try:
                out = list(await asyncio.wait_for(s.func(InEntity(typ, value, {}, "e1"), ctx), 10))
            except TimeoutError:
                pytest.fail("el transform no termina (espera de más)")
            except Exception as e:
                exc = e
    return Res(out, exc, ctx, reqs)


def strings(out) -> list[str]:
    acc: list[str] = []

    def walk(v: Any) -> None:
        if isinstance(v, str):
            acc.append(v)
        elif isinstance(v, dict):
            for k, x in v.items():
                walk(k)
                walk(x)
        elif isinstance(v, list | tuple):
            for x in v:
                walk(x)

    for e in out:
        walk([e.type_id, e.value, e.properties, e.link_label, e.link_properties, e.note])
        walk(e.attribution)
    return acc


def clean(res: Res) -> None:
    assert res.exc is None or not isinstance(res.exc, UNCONTROLLED), repr(res.exc)
    for s in strings(res.out):
        assert not any(unicodedata.category(c) == "Cc" or c in BIDI for c in s), repr(s)
    for e in res.out:
        if e.type_id == "rastro.Domain":
            assert DOMAIN_RE.match(e.value), repr(e.value)
        if e.type_id == "rastro.EmailAddress":
            assert EMAIL_RE.match(e.value), repr(e.value)


def hunter_email(i: int = 1, **extra: Any) -> dict[str, Any]:
    return {
        "value": f"u{i}@ejemplo.example", "type": "personal", "confidence": 90,
        "first_name": "Ana", "last_name": "Ruiz", "position": "CTO",
        "phone_number": "+34 600 PHONECANARY", "linkedin": "https://linkedin.com/in/LINKEDINCANARY",
        "twitter": "TWITTERCANARY", "sources": [{"uri": "https://SOURCECANARY.example/p"}],
        **extra,
    }  # fmt: skip


CANARIES = ["PHONECANARY", "LINKEDINCANARY", "TWITTERCANARY", "SOURCECANARY"]


def hunter(emails=None, status=None, headers=None, data=None, verify=None):
    def h(req: httpx.Request) -> httpx.Response:
        if status:
            return J({"errors": [{"details": "x"}]}, status, headers)
        if req.url.path.endswith("/email-verifier"):
            d = verify or {"status": "valid", "score": 88, "email": "a@ejemplo.example",
                           "sources": [{"uri": "https://SOURCECANARY.example/p"}],
                           "phone_number": "PHONECANARY"}  # fmt: skip
            return J({"data": d})
        if data is not None:
            return J(data)
        em = emails if emails is not None else [hunter_email()]
        return J({"data": {"domain": "ejemplo.example", "emails": em}, "meta": {"results": 1}})

    return h


def viewdns(matches=None, status=None, headers=None, body=None):
    def h(req: httpx.Request) -> httpx.Response:
        if status:
            return J({"error": "x"}, status, headers)
        if body is not None:
            return J(body)
        m = matches if matches is not None else [
            {"domain": "uno.example", "created_date": "2020-01-01", "registrar": "Reg"}]  # fmt: skip
        return J({"query": {"tool": "reversewhois"}, "response": {"matches": m}})

    return h


def whoisxml(domains=None, status=None, headers=None, body=None):
    def h(req: httpx.Request) -> httpx.Response:
        if status:
            return J({"message": "x"}, status, headers)
        if body is not None:
            return J(body)
        d = domains if domains is not None else ["uno.example"]
        return J({"domainsCount": len(d), "domainsList": d})

    return h


def maker(tid: str):
    return {H_DOM: hunter, H_VER: hunter, VDNS: viewdns, WXML: whoisxml}[tid]


def inp(tid: str) -> tuple[str, str]:
    return {
        H_DOM: ("rastro.Domain", "ejemplo.example"),
        H_VER: ("rastro.EmailAddress", "ana@ejemplo.example"),
        VDNS: ("rastro.EmailAddress", "ana@ejemplo.example"),
        WXML: ("rastro.EmailAddress", "ana@ejemplo.example"),
    }[tid]


# --- Minimización --------------------------------------------------------------------------


async def test_hunter_no_guarda_telefono_linkedin_twitter_ni_sources():
    """F6b3-07/D2: nunca teléfono, LinkedIn ni Twitter, ni las URL de las fuentes."""
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter())
    assert res.out and res.exc is None
    b = res.blob()
    for c in CANARIES:
        assert c not in b, c
    assert "u1@ejemplo.example" in b and "CTO" in b  # control positivo


async def test_hunter_guarda_confianza_tipo_y_cargo():
    """F6b3-07: correo, nombre, cargo, confianza y tipo sí se guardan."""
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter())
    b = res.blob()
    assert "Ana" in b and "90" in b and "personal" in b


async def test_hunter_verify_no_guarda_sources_ni_telefono():
    """F6b3-07: la verificación guarda estado y puntuación, nada más de lo que trae."""
    res = await run(H_VER, "rastro.EmailAddress", "ana@ejemplo.example", hunter())
    b = res.blob()
    assert res.out and "valid" in b and "88" in b
    for c in CANARIES:
        assert c not in b


async def test_hunter_clave_en_cabecera_no_en_url():
    """F6b3-07: la clave viaja en X-API-KEY, nunca en la URL."""
    for tid in (H_DOM, H_VER):
        typ, val = inp(tid)
        res = await run(tid, typ, val, hunter())
        assert res.reqs
        for rq in res.reqs:
            assert rq.headers.get("x-api-key") == KEY
            assert KEY not in str(rq.url) and "api_key" not in rq.url.params
            assert rq.url.host == "api.hunter.io"


async def test_viewdns_clave_solo_en_query_y_no_en_raws_ni_salidas():
    """F6b3-08: la clave (que viaja en la query) nunca sale en la procedencia ni en nada guardado."""
    for mode in ({}, {"status": 401}, {"status": 429}, {"status": 500}, {"body": "x"}):
        res = await run(VDNS, *inp(VDNS), viewdns(**mode))
        assert KEY not in res.blob(), mode
        assert all(KEY not in url for _, url in res.ctx.raws)
        assert all(rq.url.host == "api.viewdns.info" for rq in res.reqs)
    ok = await run(VDNS, *inp(VDNS), viewdns())
    assert ok.reqs and any(rq.url.params.get("apikey") == KEY for rq in ok.reqs)


async def test_whoisxml_clave_en_cabecera_y_no_en_url_ni_cuerpo():
    """F6b3-08: WhoisXML lleva la clave en X-Authentication-Token, no en URL ni en cuerpo."""
    res = await run(WXML, *inp(WXML), whoisxml())
    assert res.reqs and res.out
    for rq in res.reqs:
        assert rq.method == "POST" and rq.url.host == "reverse-whois.whoisxmlapi.com"
        assert rq.headers.get("x-authentication-token") == KEY
        assert KEY not in str(rq.url) and KEY.encode() not in rq.content


@pytest.mark.parametrize("tid", ALL)
@pytest.mark.parametrize(
    "mode",
    [{}, {"status": 401}, {"status": 403}, {"status": 404}, {"status": 429, "headers":
     {"retry-after": "999999999"}}, {"status": 500}],
)  # fmt: skip
async def test_clave_y_datos_de_mas_nunca_en_salida_logs_errores_ni_raws(tid, mode):
    """F6b3-07/08 y RNF datos personales: ni clave ni «Nunca» en ninguna superficie."""
    typ, val = inp(tid)
    res = await run(tid, typ, val, maker(tid)(**mode))
    clean(res)
    assert KEY not in res.blob()
    for c in CANARIES:
        assert c not in res.blob()
    if mode.get("status"):
        assert not res.out


@pytest.mark.parametrize("tid", ALL)
async def test_sin_clave_no_sale_nada_o_falla_controlado(tid):
    """F6b3-07/08: sin clave (obligatoria) no hay resultados ni peticiones con clave vacía."""
    typ, val = inp(tid)
    for key in (None, ""):
        res = await run(tid, typ, val, maker(tid)(), key=key)
        clean(res)
        assert not res.out


# --- Entradas hostiles ---------------------------------------------------------------------

HOSTILE = ["a.com&api_key=zzz", "a.com/../x", "a.com?apikey=zzz&q=y", "a.com\r\nX-Inj: 1", "a b.com",
           "http://a.com", "ñandú.es", "x" * 1000 + ".com", "", " ", "a.com\x00", "..", "%2e%2e",
           "a.com#f", "javascript:alert(1)", "a@b.com&q=z"]  # fmt: skip
ALLOWED = {
    H_DOM: {"domain", "limit", "offset", "type", "seniority", "department", "required_field"},
    H_VER: {"email"},
    VDNS: {"q", "apikey", "output", "page"},
}


@pytest.mark.parametrize("value", HOSTILE)
@pytest.mark.parametrize("tid", [H_DOM, H_VER, VDNS, WXML])
async def test_entrada_hostil_no_inyecta_parametros_ni_cambia_host(tid, value):
    """F6b3-07/08: dominio o correo hostil no añade parámetros, cabeceras ni cambia de host."""
    typ, _ = inp(tid)
    res = await run(tid, typ, value, maker(tid)())
    clean(res)
    for rq in res.reqs:
        assert rq.url.host in {"api.hunter.io", "api.viewdns.info", "reverse-whois.whoisxmlapi.com"}
        assert "\n" not in str(rq.url) and "\r" not in str(rq.url) and not rq.url.fragment
        if tid in ALLOWED:
            assert set(rq.url.params.keys()) <= ALLOWED[tid], dict(rq.url.params)
            keys = [k for k in ("domain", "email", "q") if k in rq.url.params]
            for k in keys:
                assert len(rq.url.params.get_list(k)) == 1
        assert not any("x-inj" in h.lower() for h in rq.headers)
        assert rq.url.path in ("/v2/domain-search", "/v2/email-verifier", "/reversewhois/",
                               "/api/v2"), rq.url.path  # fmt: skip


# --- Salidas hostiles ----------------------------------------------------------------------

BAD_DOMAINS = ["A.COM", "http://evil.example", "https://evil.example/x", "a..com", "a b.com",
               "evil‮.com", "a.com\n", "a.com\r\nX: 1", "-", "", None, 12, ["x.com"],
               {"d": "x.com"}, "x" * 300 + ".com", "javascript:alert(1)", "a.com/../x",
               "a.com?x=1", "ok.example", "u\x00.com", " pad.example ", "a_b.com"]  # fmt: skip


async def test_viewdns_dominios_hostiles_se_descartan_o_normalizan():
    """F6b3-08: los dominios devueltos se validan (sin .., espacios, bidi, esquema ni mayúsculas)."""
    m = [{"domain": d, "created_date": "2020-01-01", "registrar": "R"} for d in BAD_DOMAINS]
    res = await run(VDNS, *inp(VDNS), viewdns(matches=m), limit=100)
    clean(res)
    vals = [e.value for e in res.out]
    assert "ok.example" in vals
    assert all(v == v.lower() for v in vals)
    assert not any(v in vals for v in ("http://evil.example", "a..com", "evil‮.com"))


async def test_whoisxml_dominios_hostiles_se_descartan_o_normalizan():
    """F6b3-08: igual en WhoisXML, con la lista de cadenas y con elementos que no son cadenas."""
    res = await run(WXML, *inp(WXML), whoisxml(domains=BAD_DOMAINS), limit=100)
    clean(res)
    vals = [e.value for e in res.out]
    assert "ok.example" in vals and all(v == v.lower() for v in vals)


@pytest.mark.parametrize("tid", [VDNS, WXML])
@pytest.mark.parametrize(
    "body",
    [None, [], "x", 5, {}, {"response": None}, {"response": []}, {"response": {"matches": None}},
     {"response": {"matches": {"a": 1}}}, {"response": {"matches": "x"}}, {"response": {"matches": [None, 1]}},
     {"domainsList": None}, {"domainsList": "a.com"}, {"domainsList": {"a": "b"}},
     {"domainsCount": "mucho"}, {"error": {"x": 1}}],
)  # fmt: skip
async def test_reverse_whois_tipos_inesperados(tid, body):
    """F6b3-08: null, números, listas u objetos donde no toca no rompen."""
    res = await run(tid, *inp(tid), maker(tid)(body=body))
    clean(res)


async def test_reverse_whois_campos_de_registro_hostiles():
    """F6b3-08: fecha y registrador con control, bidi o tipos raros no rompen ni se cuelan."""
    m = [{"domain": "a.example", "created_date": ["x"], "registrar": "R‮\x00eg\n"},
         {"domain": "b.example", "created_date": 20200101, "registrar": {"a": 1}},
         {"domain": "c.example", "created_date": "x\ny", "registrar": None}]  # fmt: skip
    res = await run(VDNS, *inp(VDNS), viewdns(matches=m))
    clean(res)


@pytest.mark.parametrize(
    "emails",
    [None, {}, "x", 7, [None], [1, "a"], [{}], [{"value": None}], [{"value": ["a@b.com"]}],
     [hunter_email(confidence="alta", type=["x"], position=5, first_name={"a": 1})],
     [hunter_email(confidence=10**400, sources="x")],
     [hunter_email(value="a@b.com\nBcc: z@z.com")], [hunter_email(value="no-es-correo")],
     [hunter_email(value="ev‮il@a.com", first_name="A\x00n‮a", position="C\x07TO")],
     [hunter_email(value="<a@b.com>")], [hunter_email(value="x@y")]],
)  # fmt: skip
async def test_hunter_correos_con_tipos_y_valores_hostiles(emails):
    """F6b3-07: correos y nombres hostiles o con tipos inesperados no rompen ni salen sin limpiar."""
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter(emails=emails))
    clean(res)
    for c in CANARIES:
        assert c not in res.blob()


@pytest.mark.parametrize("data", [None, [], "x", 5, {"emails": None}, {"data": []}])
async def test_hunter_data_con_forma_inesperada(data):
    """F6b3-07: `data` null, lista o número no rompe."""
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter(data=data))
    clean(res)


@pytest.mark.parametrize(
    "verify",
    [{"status": ["x"], "score": "alto"}, {"status": "v\x00al‮id", "score": 10**400},
     {"status": None, "score": None}, {}],
)  # fmt: skip
async def test_hunter_verify_hostil(verify):
    """F6b3-07: estado y puntuación hostiles no se cuelan ni rompen."""
    res = await run(H_VER, "rastro.EmailAddress", "ana@ejemplo.example", hunter(verify=verify))
    clean(res)


@pytest.mark.parametrize("tid", ALL)
async def test_json_roto_y_respuesta_enorme(tid):
    """F6b3-07/08: JSON roto, vacío o de varios MB no rompen ni agotan el tiempo."""
    typ, val = inp(tid)
    for body in (b"{rota", b"", b"\xff\xfe\x00", b"[" * 5000, b'{"a":"' + b"A" * 6_000_000 + b'"}'):
        res = await run(tid, typ, val, lambda r, b=body: httpx.Response(200, content=b))
        clean(res)
        assert KEY not in res.blob()


# --- Límites -------------------------------------------------------------------------------


async def test_hunter_ctx_limit_respetado():
    """F6b3-07: no devuelve más correos que ctx.limit."""
    em = [hunter_email(i) for i in range(50)]
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter(emails=em), limit=4)
    assert len([e for e in res.out if e.type_id == "rastro.EmailAddress"]) <= 4


async def test_hunter_lista_enorme_no_se_pagina_sin_fin():
    """F6b3-07: una respuesta siempre llena no provoca peticiones sin límite."""
    em = [hunter_email(i) for i in range(1000)]
    res = await run(H_DOM, "rastro.Domain", "ejemplo.example", hunter(emails=em), limit=12)
    assert len(res.reqs) <= 5


@pytest.mark.parametrize("tid", [VDNS, WXML])
async def test_reverse_whois_ctx_limit_y_lista_enorme(tid):
    """F6b3-08: como mucho ctx.limit dominios aunque la fuente devuelva miles (una respuesta enorme puede rechazarse con error controlado)."""
    doms = [f"d{i}.example" for i in range(2_000)]
    h = viewdns(matches=[{"domain": d} for d in doms]) if tid == VDNS else whoisxml(doms)
    res = await run(tid, *inp(tid), h, limit=7)
    clean(res)
    assert 0 < len(res.out) <= 7 and len(res.reqs) <= 5


@pytest.mark.parametrize("tid", ALL)
async def test_paginacion_infinita_y_retry_after_absurdo(tid):
    """F6b3-07/08: Link/next sin fin y retry-after enorme no cuelgan ni repiten sin tope."""
    link = {"link": '<https://x/y?page=2>; rel="next"', "retry-after": "99999999999"}
    typ, val = inp(tid)
    res = await run(tid, typ, val, maker(tid)(status=429, headers=link))
    clean(res)
    assert len(res.reqs) <= 6 and not res.out


# --- Flags (F6b3-10) -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tid", "paises"),
    [(H_DOM, ("francia", "ue")), (H_VER, ("francia", "ue")), (VDNS, ("australia",)),
     (WXML, ("ee. uu.", "estados unidos", "eeuu"))],
)  # fmt: skip
def test_flags_rgpd(tid, paises):
    """F6b3-10: personal_data=true, active=false y aviso que nombra el país de destino."""
    s = spec(tid)
    assert s.personal_data is True and s.active is False
    assert s.disclaimer and s.disclaimer.strip()
    assert any(p in s.disclaimer.lower() for p in paises), s.disclaimer
