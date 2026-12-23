"""Adversariales a ciegas de `people` (F6b3-05, F6b3-06, F6b3-10; minimización de F6b-3-PLAN D2)."""
# ruff: noqa: E501

import asyncio
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import pytest
import respx

from rastro_sdk import InEntity
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext
from rastro_sdk.transforms_loader import load_transforms

PKG = Path(__file__).resolve().parents[1]
GH_USER, GH_EMAILS, GH_GRAV = (
    "people.github.username",
    "people.github.commit_emails",
    "people.gravatar.email",
)
KEY = "KEYCANARY-9f3a77c1"
MAIL = "  Ana.Ruiz@Ejemplo.example "
BIDI = set("‪‫‬‭‮⁦⁧⁨⁩‎‏؜")
UNCONTROLLED = (TypeError, AttributeError, KeyError, IndexError, AssertionError, RecursionError)
EMAIL_RE = re.compile(r"^[^\s@<>\"']+@[^\s@<>\"']+\.[^\s@<>\"']+$")
_SPECS: dict[str, Any] = {}


@dataclass
class Res:
    out: list[Any]
    exc: Exception | None
    ctx: FakeContext
    reqs: list[httpx.Request]

    def blob(self) -> str:
        parts = [repr(self.out), repr(self.ctx.logs), repr(self.ctx.raws), repr(self.exc)]
        parts.append(str(self.exc))
        return "\n".join(parts)


def J(obj: Any, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, json=obj, headers=headers)


async def run(tid, typ, value, handler, *, key=None, limit=12) -> Res:
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    s = _SPECS[tid]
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


def gh_handler(profile=None, repos=None, commits=None, status=None, headers=None):
    def h(req: httpx.Request) -> httpx.Response:
        if status:
            return J({"message": "x"}, status, headers)
        p = req.url.path
        if re.fullmatch(r"/users/[^/]+", p):
            return J(profile if profile is not None else PROFILE)
        if re.fullmatch(r"/users/[^/]+/repos", p):
            return J(repos if repos is not None else REPOS)
        if re.fullmatch(r"/repos/[^/]+/[^/]+/commits", p):
            return J(commits if commits is not None else COMMITS)
        return J({"message": "Not Found"}, 404)

    return h


PROFILE = {
    "login": "anaruiz", "name": "Ana Ruiz", "company": "Acme", "blog": "https://ana.example",
    "location": "Madrid", "created_at": "2015-01-01T00:00:00Z", "public_repos": 7,
    "followers": 33, "email": "PROFILE-EMAIL-CANARY@leak.example", "hireable": True,
    "twitter_username": "TWITTERCANARY", "bio": "B" * 5000,
}  # fmt: skip
REPOS = [{"name": "r1", "fork": False, "owner": {"login": "anaruiz"}}]
COMMITS = [
    {
        "commit": {
            "author": {"name": "Ana", "email": "ana@ejemplo.example"},
            "committer": {"email": "COMMITTER-CANARY@x.example"},
            "message": "MESSAGECANARY fix",
        }
    }
]
GRAV = {
    "hash": "x", "display_name": "Ana R", "profile_url": "https://gravatar.com/anaruiz",
    "avatar_url": "https://0.gravatar.com/avatar/abc", "location": "Madrid",
    "job_title": "CTO", "company": "Acme",
    "verified_accounts": [{"service_type": "github", "url": "https://github.com/anaruiz"}],
    "contact_info": {"email": "CONTACT-CANARY@x.example", "phone": "+34 600 PHONECANARY"},
    "payments": {"links": [{"label": "PAYCANARY", "url": "https://pay.example/PAYCANARY"}]},
    "links": [{"label": "LINKCANARY", "url": "https://LINKCANARY.example"}],
    "gallery": [{"url": "https://GALLERYCANARY.example/i.png"}],
}  # fmt: skip
CANARIES = [
    "PROFILE-EMAIL-CANARY", "TWITTERCANARY", "COMMITTER-CANARY", "MESSAGECANARY",
    "CONTACT-CANARY", "PHONECANARY", "PAYCANARY", "LINKCANARY", "GALLERYCANARY",
]  # fmt: skip


def gravatar(status=None, content=None, body=None, headers=None):
    def h(req: httpx.Request) -> httpx.Response:
        if content is not None:
            return httpx.Response(200, content=content)
        return J(body if body is not None else GRAV, status or 200, headers)

    return h


# --- Minimización (D2 «Nunca») -------------------------------------------------------------


async def test_github_username_no_guarda_correo_hireable_twitter_ni_bio_larga():
    """F6b3-05/D2: nunca el correo del perfil, hireable ni twitter; bio recortada a 300."""
    res = await run(GH_USER, "rastro.Username", "anaruiz", gh_handler(), key=KEY)
    assert res.out and res.exc is None
    b = res.blob()
    for c in ("PROFILE-EMAIL-CANARY", "TWITTERCANARY", "hireable"):
        assert c not in b
    assert "B" * 301 not in b
    assert "Ana Ruiz" in b and "Madrid" in b  # control positivo


async def test_gravatar_no_guarda_contacto_pagos_links_ni_galeria():
    """F6b3-06/D2: nunca contact_info, payments, links ni gallery."""
    res = await run(GH_GRAV, "rastro.EmailAddress", MAIL, gravatar(), key=KEY)
    assert res.out
    b = res.blob()
    for c in CANARIES:
        assert c not in b, c
    assert "github.com/anaruiz" in b and "Ana R" in b  # cuentas verificadas y nombre


async def test_gravatar_correo_en_claro_nunca_en_logs_errores_ni_raws():
    """F6b3-06: el correo no sale en la procedencia (solo su SHA-256), ni en errores ni logs."""
    modes = [gravatar(), gravatar(status=404), gravatar(status=500), gravatar(status=429),
             gravatar(status=401), gravatar(content=b"{rota")]  # fmt: skip
    for m in modes:
        res = await run(GH_GRAV, "rastro.EmailAddress", MAIL, m, key=KEY)
        leaked = [res.exc, res.ctx.logs, res.ctx.raws]
        for part in leaked:
            low = repr(part).lower()
            assert "ana.ruiz" not in low and "ejemplo.example" not in low, repr(part)
        for rq in res.reqs:
            assert "ana.ruiz" not in str(rq.url).lower()


async def test_gravatar_usa_sha256_del_correo_normalizado():
    """F6b3-06: consulta por SHA-256 del correo en minúsculas y sin espacios."""
    res = await run(GH_GRAV, "rastro.EmailAddress", MAIL, gravatar(), key=KEY)
    digest = hashlib.sha256(MAIL.strip().lower().encode()).hexdigest()
    assert res.reqs and all(digest in str(r.url) for r in res.reqs)
    assert all(r.url.host == "api.gravatar.com" for r in res.reqs)


# --- La clave nunca sale -------------------------------------------------------------------

MODES = {
    "ok": {}, "401": {"status": 401}, "403": {"status": 403}, "404": {"status": 404},
    "429": {"status": 429, "headers": {"retry-after": "999999999"}}, "500": {"status": 500},
}  # fmt: skip


def _handlers(tid: str, mode: dict[str, Any]):
    if tid == GH_GRAV:
        return gravatar(**mode)
    return gh_handler(**mode)


@pytest.mark.parametrize("tid", [GH_USER, GH_EMAILS, GH_GRAV])
@pytest.mark.parametrize("mode", list(MODES))
async def test_clave_y_datos_de_mas_no_aparecen_en_ninguna_salida(tid, mode):
    """F6b3-05/06 y RNF datos personales: ni clave ni «Nunca» en logs, raws, errores o salida."""
    typ = "rastro.EmailAddress" if tid == GH_GRAV else "rastro.Username"
    value = MAIL if tid == GH_GRAV else "anaruiz"
    res = await run(tid, typ, value, _handlers(tid, MODES[mode]), key=KEY)
    clean(res)
    assert KEY not in res.blob()
    for c in CANARIES:
        assert c not in res.blob()
    for rq in res.reqs:
        assert KEY not in str(rq.url)


@pytest.mark.parametrize("tid", [GH_USER, GH_EMAILS])
async def test_github_clave_opcional_ausente_o_presente(tid):
    """F6b3-05: token opcional; sin él se consulta igual, con él nunca va en la URL."""
    for key in (None, "", KEY):
        res = await run(tid, "rastro.Username", "anaruiz", gh_handler(), key=key)
        assert res.exc is None and res.reqs
        assert all(KEY not in str(r.url) for r in res.reqs)
        if key is None or key == "":
            assert not any("authorization" in r.headers for r in res.reqs)


# --- Entradas hostiles ---------------------------------------------------------------------

HOSTILE_LOGINS = ["../admin", "..", "%2e%2e", "%2e%2e/%2e%2e/x", "a/b", "a%2Fb", "a?x=1", "a#f",
                  "ñandú", "ana\nruiz", "ana\r\nX-A: 1", "x" * 1000, "", " ", "a b", "ana\x00"]  # fmt: skip


@pytest.mark.parametrize("login", HOSTILE_LOGINS)
@pytest.mark.parametrize("tid", [GH_USER, GH_EMAILS])
async def test_github_login_hostil_no_escapa_de_users(tid, login):
    """F6b3-05: un login hostil no cambia el endpoint (sin ../, sin / ni ?)."""
    res = await run(tid, "rastro.Username", login, gh_handler(), key=KEY)
    assert res.exc is None or not isinstance(res.exc, UNCONTROLLED), repr(res.exc)
    for rq in res.reqs:
        assert rq.url.host == "api.github.com"
        segs = rq.url.raw_path.decode().split("?")[0].split("/")[1:]
        assert segs[0] in ("users", "repos") and len(segs) in (2, 3, 4), segs
        assert all(unquote(s) not in (".", "..") for s in segs), segs
        assert not any(c in unquote(s) for s in segs for c in "\r\n\x00"), segs
        assert "x=1" not in str(rq.url.query) and not rq.url.fragment


@pytest.mark.parametrize(
    "mail", ["a@b", "x" * 1000 + "@e.com", "a@b.com\nBcc: z@z.com", "a b@c.com", "ñ@ñ.es", "", "@@"]
)
async def test_gravatar_correo_hostil_no_rompe(mail):
    """F6b3-06: correos malformados u hostiles no provocan fallos sin control."""
    res = await run(GH_GRAV, "rastro.EmailAddress", mail, gravatar(), key=KEY)
    clean(res)
    assert all(r.url.host == "api.gravatar.com" for r in res.reqs)


# --- Salidas hostiles ----------------------------------------------------------------------


async def test_github_perfil_con_urls_peligrosas_y_control():
    """F6b3-05: javascript:/data: no se guardan; sin caracteres de control ni bidi."""
    prof = dict(PROFILE, blog="javascript:alert(1)", name="An\x00a‮Ruiz\n", company="A\x07cme",
                location="Mad⁦rid")  # fmt: skip
    res = await run(GH_USER, "rastro.Username", "anaruiz", gh_handler(profile=prof), key=KEY)
    clean(res)
    assert not any(s.lower().startswith(("javascript:", "data:")) for s in strings(res.out))
    for blog in ("data:text/html;base64,AAAA", "http://ana.example", "vbscript:x"):
        r2 = await run(
            GH_USER, "rastro.Username", "a", gh_handler(profile=dict(PROFILE, blog=blog))
        )
        clean(r2)
        webs = [e.value for e in r2.out if e.type_id == "rastro.Website"]
        assert not any(w.lower().startswith(("data:", "vbscript:", "http://")) for w in webs), webs


@pytest.mark.parametrize(
    "bad", [None, [], [1, 2], 42, "texto", {"login": None}, {"login": 5, "name": ["x"]},
            {"public_repos": "muchos", "followers": [], "created_at": 7, "name": {"a": 1}}],
)  # fmt: skip
async def test_github_perfil_con_tipos_inesperados(bad):
    """F6b3-05: tipos inesperados (null, números, listas) no rompen el transform."""
    res = await run(GH_USER, "rastro.Username", "anaruiz", gh_handler(profile=bad))
    clean(res)


@pytest.mark.parametrize(
    "repos",
    [None, {}, {"message": "x"}, "x", 7, [None], [1, "a"], [{"name": None}], [{"name": ["x"]}],
     [{"name": "../../etc", "fork": False}], [{"name": "a/b", "fork": False}],
     [{"name": "ok", "fork": "no", "owner": []}], [{"name": "r\nx", "fork": False}]],
)  # fmt: skip
async def test_github_repos_con_forma_inesperada(repos):
    """F6b3-05: repos con forma inesperada o nombres hostiles no escapan ni rompen."""
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(repos=repos))
    clean(res)
    for rq in res.reqs[1:]:
        segs = rq.url.raw_path.decode().split("/")[1:]
        assert len(segs) == 4 and all(unquote(s) not in (".", "..") for s in segs), segs


@pytest.mark.parametrize(
    "commits",
    [None, {}, [None], [1], [{}], [{"commit": None}], [{"commit": {"author": []}}],
     [{"commit": {"author": {"email": None}}}], [{"commit": {"author": {"email": 5}}}],
     [{"commit": {"author": {"email": ["a@b.com"]}}}]],
)  # fmt: skip
async def test_github_commits_con_forma_inesperada(commits):
    """F6b3-05: commits con tipos inesperados no rompen."""
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(commits=commits))
    clean(res)


async def test_github_correos_hostiles_se_descartan_o_limpian():
    """F6b3-05: correos con espacios, saltos, bidi o sin forma no salen como EmailAddress."""
    bad = ["a@b.com\nBcc: z@z.com", "a b@c.com", "no-es-correo", "x@y", "ev‮il@a.com", "",
           "<a@b.com>", "a@b.com\x00"]  # fmt: skip
    cm = [{"commit": {"author": {"email": e}}} for e in [*bad, "ok@ejemplo.example"]]
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(commits=cm))
    clean(res)
    assert all(EMAIL_RE.match(e.value) for e in res.out), [e.value for e in res.out]
    assert "ok@ejemplo.example" in [e.value for e in res.out]


async def test_gravatar_urls_y_nombres_hostiles():
    """F6b3-06: javascript:/data:/http: no salen; sin control ni bidi en nombres."""
    body = dict(GRAV, display_name="An\x00a‮ R\n", profile_url="javascript:alert(1)",
                avatar_url="data:image/svg+xml;base64,AAAA", job_title="C\x07TO",
                verified_accounts=[{"service_type": "x", "url": "http://insegura.example/a"},
                                   {"service_type": "y", "url": "javascript:1"},
                                   {"service_type": "z", "url": None}, None, 5])  # fmt: skip
    res = await run(GH_GRAV, "rastro.EmailAddress", MAIL, gravatar(body=body), key=KEY)
    clean(res)
    for s in strings(res.out):
        assert not s.lower().startswith(("javascript:", "data:", "http://")), s


@pytest.mark.parametrize(
    "body", [None, [], "x", 5, {"display_name": None}, {"display_name": ["a"], "location": 1},
             {"verified_accounts": {"a": 1}}, {"verified_accounts": "x"}, {"company": {"a": 1}}],
)  # fmt: skip
async def test_gravatar_tipos_inesperados(body):
    """F6b3-06: tipos inesperados en el perfil no rompen el transform."""
    res = await run(GH_GRAV, "rastro.EmailAddress", MAIL, gravatar(body=body))
    clean(res)


@pytest.mark.parametrize("tid", [GH_USER, GH_EMAILS, GH_GRAV])
async def test_json_roto_y_respuesta_enorme(tid):
    """F6b3-05/06: JSON roto o cuerpo de varios MB no rompen ni agotan el tiempo."""
    typ = "rastro.EmailAddress" if tid == GH_GRAV else "rastro.Username"
    value = MAIL if tid == GH_GRAV else "anaruiz"
    for body in (b"{rota", b"", b"\xff\xfe\x00", b"[" * 5000, b'{"a":"' + b"A" * 6_000_000 + b'"}'):
        res = await run(tid, typ, value, lambda r, b=body: httpx.Response(200, content=b))
        clean(res)


# --- Límites y paginación ------------------------------------------------------------------


async def test_github_max_5_repos_sin_forks():
    """F6b3-05: solo repos propios (sin forks) y como mucho 5."""
    repos = [{"name": f"f{i}", "fork": True} for i in range(5)]
    repos += [{"name": f"r{i}", "fork": False} for i in range(9)]
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(repos=repos))
    asked = {r.url.path.split("/")[3] for r in res.reqs if r.url.path.startswith("/repos/")}
    assert asked and len(asked) <= 5 and not any(a.startswith("f") for a in asked), asked


async def test_github_max_20_correos_sin_noreply_ni_repetidos():
    """F6b3-05: 20 correos como mucho, sin noreply y sin repetir (mayúsculas incluidas)."""
    cm = [{"commit": {"author": {"email": f"u{i}@ejemplo.example"}}} for i in range(60)]
    cm += [{"commit": {"author": {"email": e}}} for e in (
        "123+ana@users.noreply.github.com", "ana@users.noreply.github.com", "NoReply@github.com",
        "U1@EJEMPLO.EXAMPLE")]  # fmt: skip
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(commits=cm), limit=100)
    vals = [e.value.lower() for e in res.out]
    assert 0 < len(vals) <= 20 and len(set(vals)) == len(vals)
    assert not any("noreply" in v for v in vals)


async def test_github_ctx_limit_respetado():
    """F6b3-05: ctx.limit acota los correos devueltos."""
    cm = [{"commit": {"author": {"email": f"u{i}@ejemplo.example"}}} for i in range(30)]
    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", gh_handler(commits=cm), limit=3)
    assert len(res.out) <= 3


async def test_github_paginacion_infinita_acotada():
    """F6b3-05: un Link rel=next sin fin no provoca peticiones sin límite."""
    link = {"link": '<https://api.github.com/x?page=2>; rel="next"'}
    cm = [{"commit": {"author": {"email": f"u{i}@ejemplo.example"}}} for i in range(100)]
    repos = [{"name": f"r{i}", "fork": False} for i in range(100)]

    def h(req: httpx.Request) -> httpx.Response:
        body = repos if req.url.path.endswith("/repos") else cm
        return J(body, 200, link)

    res = await run(GH_EMAILS, "rastro.Username", "anaruiz", h)
    assert len(res.reqs) <= 25 and len(res.out) <= 20


@pytest.mark.parametrize("status", [401, 403, 404, 429, 500, 502])
async def test_github_estados_de_error_con_retry_after_absurdo(status):
    """F6b3-05: errores HTTP y retry-after enorme acaban rápido y sin salida falsa."""
    h = gh_handler(status=status, headers={"retry-after": "99999999999"})
    for tid in (GH_USER, GH_EMAILS):
        res = await run(tid, "rastro.Username", "anaruiz", h, key=KEY)
        clean(res)
        assert not res.out


# --- Flags (F6b3-10) -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("tid", "pais"),
    [(GH_USER, "EE. UU."), (GH_EMAILS, "EE. UU."), (GH_GRAV, "EE. UU.")],
)
def test_flags_rgpd(tid, pais):
    """F6b3-10: personal_data=true, active=false y aviso que nombra el país de destino."""
    if not _SPECS:
        _SPECS.update({s.id: s for s in load_transforms(load_manifest(PKG))})
    s = _SPECS[tid]
    assert s.personal_data is True and s.active is False
    assert s.disclaimer and s.disclaimer.strip()
    low = s.disclaimer.lower()
    assert any(p in low for p in (pais.lower(), "estados unidos", "eeuu", "ee.uu"))
