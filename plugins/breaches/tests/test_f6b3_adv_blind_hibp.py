"""F6b3-09/10 (a ciegas): intentar romper `breaches.hibp.*` solo desde el contrato."""

import json
import re
from typing import Any

import httpx
import pytest
import respx
from breaches_tests_helpers import PKG

from rastro_sdk import InEntity
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

EMAIL = "ana.ruiz@ejemplo.example"
KEY = "K3Y-hibp-canary-0123456789abcdef"
EMAIL_ID = "breaches.hibp.email"
PASTES_ID = "breaches.hibp.pastes"
CANARIES = ("PW-CANARY-1", "HASH-CANARY-2", "mail-canary@x.example", "+34600111222", "203.0.113.77")
SPECS = {s.id: s for s in load_transforms(load_manifest(PKG))}


def _breach(**over: Any) -> dict[str, Any]:
    base = {
        "Name": "Adobe",
        "Title": "Adobe",
        "Domain": "adobe.com",
        "BreachDate": "2013-10-04",
        "AddedDate": "2013-12-04T00:00:00Z",
        "ModifiedDate": "2022-05-15T23:52:49Z",
        "PwnCount": 152445165,
        "Description": "Plain description.",
        "DataClasses": ["Email addresses", "Password hints"],
        "IsVerified": True,
        "IsSensitive": False,
        "IsFabricated": False,
        "IsSpamList": False,
        "LogoPath": "https://haveibeenpwned.com/Content/Images/PwnedLogos/Adobe.png",
        "Password": CANARIES[0],
        "PasswordHash": CANARIES[1],
        "Email": CANARIES[2],
        "Phone": CANARIES[3],
        "IP": CANARIES[4],
        "Nested": {"Password": CANARIES[0], "list": [{"Email": CANARIES[2]}]},
        "Unknown": "zzz",
    }
    return {**base, **over}


async def run(
    tid: str = EMAIL_ID,
    *,
    resp: httpx.Response | None = None,
    key: str | None = KEY,
    limit: int = 12,
    value: str = EMAIL,
) -> tuple[list[Any], FakeContext, BaseException | None, Any]:
    s = SPECS[tid]
    err: BaseException | None = None
    out: list[Any] = []
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route(host="haveibeenpwned.com").mock(
            return_value=resp or httpx.Response(200, json=[_breach()])
        )
        async with httpx.AsyncClient() as http:
            ctx = FakeContext(limit=limit, settings=s.settings_defaults(), http=http, api_key=key)
            try:
                out = list(await s.func(InEntity("rastro.EmailAddress", value, {}, "e1"), ctx))
            except Exception as exc:
                err = exc
    return out, ctx, err, route


def dump(out: list[Any], ctx: FakeContext, err: BaseException | None = None) -> str:
    ents = [(e.type_id, e.value, e.properties, e.link_label) for e in out]
    return json.dumps([ents, ctx.logs, ctx.raws, str(err or "")], default=str, ensure_ascii=False)


def test_flags_and_manifest() -> None:
    """F6b3-10: personal_data, active=false, clave obligatoria, aviso de pago y de Australia."""
    for tid in (EMAIL_ID, PASTES_ID):
        s = SPECS[tid]
        assert s.personal_data is True and s.active is False
        assert s.requires_api_key == "hibp"
        assert re.search(r"pago", s.disclaimer, re.I) and "Australia" in s.disclaimer
    src = {x["id"]: x for x in load_manifest(PKG).manifest["sources"]}["hibp"]
    assert src["attribution_required"] is True and "Have I Been Pwned" in src["attribution"]
    assert "CC BY 4.0" in src["license"] and src["auth"] == "api_key"


async def test_nunca_campos_prohibidos() -> None:
    """F6b3-09: Password, hash, Email, Phone, IP y anidados no salen en nada."""
    out, ctx, err, _ = await run()
    assert err is None and out
    blob = dump(out, ctx)
    for c in CANARIES:
        assert c not in blob
    assert "zzz" not in blob and "Nested" not in blob and "LogoPath" not in blob.replace("logo", "")
    for e in out:
        assert not {"Password", "PasswordHash", "Email", "Phone", "IP"} & set(e.properties)


async def test_correo_y_clave_fuera_de_logs_raws_y_url() -> None:
    """D2/§4: el correo no va en logs ni en la URL de raws; la clave solo en la cabecera."""
    out, ctx, _err, route = await run()
    blob = dump(out, ctx)
    assert KEY not in blob
    assert all(EMAIL not in m and EMAIL.replace("@", "%40") not in m for _, m in ctx.logs)
    assert all(EMAIL not in u and "ejemplo" not in u for _, u in ctx.raws)
    req = route.calls.last.request
    assert req.headers["hibp-api-key"] == KEY
    assert KEY not in str(req.url) and KEY not in (req.content or b"").decode()
    assert req.url.host == "haveibeenpwned.com" and req.url.scheme == "https"


async def test_url_de_la_peticion() -> None:
    """Contrato HIBP v3: ruta, correo codificado y truncateResponse=false."""
    _, _, _, route = await run(value="a+b@ejemplo.example")
    url = route.calls.last.request.url
    assert url.path.startswith("/api/v3/breachedaccount/")
    assert (
        "a+b@" not in str(url).split("?")[0]
        and "a%2Bb" in str(url).lower().replace("%2b", "%2B").replace("%2B", "%2b")
    ) or "a%2b" in str(url).lower()
    assert url.params.get("truncateResponse") == "false"


@pytest.mark.parametrize("tid", [EMAIL_ID, PASTES_ID])
@pytest.mark.parametrize("key", [None, "", "   ", "\t", "abc\ndef", "abc\r\n", "ab cd", "ZZtok\n"])
async def test_clave_mala_sin_peticion(tid: str, key: str | None) -> None:
    """F6b3-09: clave vacía, en blanco o con salto de línea → error y ninguna petición."""
    out, _ctx, err, route = await run(tid, key=key)
    assert err is not None and not out
    assert not route.called
    assert KEY not in str(err) and (not key or key.strip() not in str(err) or len(key.strip()) < 2)


@pytest.mark.parametrize(
    "desc",
    [
        "<script>alert(1)</script>hola",
        'ver <a href="javascript:alert(1)">aquí</a> y <a href="https://evil.example/x">más</a>',
        "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x3c;b&#x3e;",
        '<img src=x onerror="alert(1)">texto',
        "<b>negrita</b> <i>cursiva</i>",
    ],
)
async def test_descripcion_texto_plano_sin_url(desc: str) -> None:
    """D2: la descripción HTML se guarda como texto plano, sin etiquetas ni URL."""
    out, _ctx, err, _ = await run(resp=httpx.Response(200, json=[_breach(Description=desc)]))
    assert err is None and out
    for v in out[0].properties.values():
        if isinstance(v, str):
            low = v.lower()
            assert not re.search(r"<[a-z/!]", low), v
            assert "javascript:" not in low and "onerror" not in low
            assert "http://" not in low and "https://" not in low
            assert "<script" not in low


async def test_descripcion_recortada() -> None:
    """D2: descripción enorme recortada."""
    out, _, err, _ = await run(resp=httpx.Response(200, json=[_breach(Description="x" * 50000)]))
    assert err is None
    assert all(len(v) < 5000 for v in out[0].properties.values() if isinstance(v, str))


async def test_name_con_bidi_y_controles() -> None:
    """Name con bidi/controles no llega tal cual a la entidad."""
    bad = "Ev‮il\x00\x07​Name\n"
    out, _ctx, err, _ = await run(resp=httpx.Response(200, json=[_breach(Name=bad, Title=bad)]))
    if err is None:
        for e in out:
            for s in [e.value, *[v for v in e.properties.values() if isinstance(v, str)]]:
                assert not re.search(r"[‪-‮⁦-⁩\x00-\x1f\x7f]", s), repr(s)


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        None,
        "texto",
        42,
        [None, 1, "x", [], {"Name": None}],
        [_breach(DataClasses=None)],
        [_breach(DataClasses="Passwords")],
        [_breach(DataClasses={"a": 1})],
        [_breach(DataClasses=[None, 3, {"x": 1}, "Emails"])],
        [_breach(PwnCount="mucho")],
        [_breach(PwnCount=None, IsVerified="si", IsSensitive=None)],
        [_breach(BreachDate=None, AddedDate=12, ModifiedDate=[])],
        [_breach(Name=None)],
        [_breach(Name={"a": 1})],
        [_breach(Description=None)],
        [_breach(Description=["a"])],
        {"Name": "Adobe"},
    ],
)
@pytest.mark.parametrize("tid", [EMAIL_ID, PASTES_ID])
async def test_tipos_inesperados_no_revientan(tid: str, body: Any) -> None:
    """Tipos inesperados: no hay excepción sin controlar ni filtración de canarios."""
    out, ctx, err, _ = await run(tid, resp=httpx.Response(200, json=body))
    assert err is None or isinstance(err, Exception)
    assert not isinstance(err, (TypeError, AttributeError, KeyError, IndexError)), repr(err)
    blob = dump(out, ctx, err)
    assert all(c not in blob for c in CANARIES)


@pytest.mark.parametrize("tid", [EMAIL_ID, PASTES_ID])
@pytest.mark.parametrize("content", [b"{roto", b"", b"\xff\xfe\x00", b"[" * 100000])
async def test_json_roto(tid: str, content: bytes) -> None:
    """JSON roto: error controlado, sin entidades y sin la clave en el mensaje."""
    out, ctx, err, _ = await run(tid, resp=httpx.Response(200, content=content))
    assert not out
    assert not isinstance(err, (TypeError, AttributeError, KeyError, IndexError)), repr(err)
    assert KEY not in dump(out, ctx, err)


async def test_cuerpo_enorme() -> None:
    """Un cuerpo de decenas de MiB no tumba el transform ni devuelve más que el límite."""
    big = [_breach(Name=f"B{i}") for i in range(30000)]
    out, ctx, err, _ = await run(resp=httpx.Response(200, json=big), limit=5)
    assert len(out) <= 5 and all(c not in dump(out, ctx, err) for c in CANARIES)


@pytest.mark.parametrize("limit", [0, 1, 3, 12])
async def test_limite(limit: int) -> None:
    """ctx.limit acota las entidades."""
    body = [_breach(Name=f"B{i}", Title=f"B{i}") for i in range(40)]
    out, _, err, _ = await run(resp=httpx.Response(200, json=body), limit=limit)
    assert err is None and len(out) <= max(limit, 0)


@pytest.mark.parametrize("tid", [EMAIL_ID, PASTES_ID])
async def test_404_sin_entidades(tid: str) -> None:
    """HIBP 404 = sin resultados: ni entidades ni error con datos."""
    out, _ctx, err, _ = await run(tid, resp=httpx.Response(404, json={"statusCode": 404}))
    assert out == []
    assert err is None or KEY not in str(err)


@pytest.mark.parametrize("tid", [EMAIL_ID, PASTES_ID])
@pytest.mark.parametrize("status", [401, 403, 503, 500])
async def test_errores_http_no_filtran(tid: str, status: int) -> None:
    """401/403/503: error o vacío, sin la clave ni el correo en el mensaje."""
    out, ctx, err, _ = await run(tid, resp=httpx.Response(status, text=f"{KEY} {EMAIL}"))
    assert not out
    blob = dump(out, ctx, err)
    assert KEY not in blob and EMAIL not in blob


@pytest.mark.parametrize(
    "ra", ["-5", "999999999", "abc", "", "1e9", "nan", "0", "99999999999999999999"]
)
async def test_429_retry_after_raro(ra: str) -> None:
    """429 con Retry-After negativo, enorme o no numérico: termina pronto y sin romperse."""
    import asyncio

    r = httpx.Response(429, headers={"Retry-After": ra}, text="slow")
    out, ctx, err, _ = await asyncio.wait_for(run(resp=r), timeout=20)
    assert not out
    assert not isinstance(err, (TypeError, AttributeError, KeyError, IndexError, OverflowError))
    assert KEY not in dump(out, ctx, err) and EMAIL not in dump(out, ctx, err)


async def test_pastes_sin_contenido() -> None:
    """F6b3-09: pastes solo con fuente, id, título, fecha y nº de correos; nunca contenido."""
    body = [
        {
            "Source": "Pastebin",
            "Id": "abc123",
            "Title": "dump",
            "Date": "2014-03-04T19:14:54Z",
            "EmailCount": 139,
            "Content": CANARIES[0],
            "Password": CANARIES[1],
            "Email": CANARIES[2],
            "Nested": {"x": CANARIES[3]},
        }
    ]
    out, ctx, err, route = await run(PASTES_ID, resp=httpx.Response(200, json=body))
    assert err is None and out and all(e.type_id == "rastro.Document" for e in out)
    blob = dump(out, ctx)
    assert all(c not in blob for c in CANARIES) and KEY not in blob
    assert "/pasteaccount/" in str(route.calls.last.request.url)
    assert all(EMAIL not in u for _, u in ctx.raws)


async def test_hibp_no_pega_a_otro_host() -> None:
    """La clave solo viaja a haveibeenpwned.com, aunque la respuesta sugiera otra URL."""
    body = [_breach(Domain="evil.example", LogoPath="https://evil.example/l.png")]
    with respx.mock(assert_all_called=False) as mock:
        mock.route(host="haveibeenpwned.com").mock(return_value=httpx.Response(200, json=body))
        other = mock.route(host="evil.example").mock(return_value=httpx.Response(200))
        async with httpx.AsyncClient() as http:
            s = SPECS[EMAIL_ID]
            ctx = FakeContext(limit=12, settings=s.settings_defaults(), http=http, api_key=KEY)
            await s.func(InEntity("rastro.EmailAddress", EMAIL, {}, "e1"), ctx)
        assert not other.called
