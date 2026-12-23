"""Usuario de GitHub → perfil público y correos de sus commits (API REST de GitHub).

El login sale a GitHub (EE. UU.): los dos transforms son `personal_data` (piden base jurídica y
quedan en auditoría). Minimización: del perfil solo se conservan los campos de la lista blanca
(login, nombre, empresa, blog, ubicación, fechas, contadores y bio recortada); el correo del
perfil, `hireable`, `twitter_username` y el resto se descartan antes de crear entidades, de
registrar la respuesta (`ctx.raw` recibe solo ese resumen) y de escribir en el log. De los
commits solo se lee el correo del autor, en repos propios (no forks), sin mensajes. El token
opcional va solo en `Authorization`.
"""

import re
from typing import Any
from urllib.parse import quote, urlsplit

from rastro_sdk import transform

from ._common import (
    SourceError,
    api_headers,
    count,
    date,
    domain_of,
    dump,
    get_json,
    https_url,
    text,
)

API = "https://api.github.com"
SOURCE = "people.github"
LABEL = "GitHub"
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,63}")
MAX_BIO = 300
MAX_REPOS = 5
MAX_EMAILS = 20
PAGE = "30"
HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
DISCLAIMER = (
    "El nombre de usuario se envía a GitHub (Microsoft, EE. UU.). Su política de uso aceptable "
    "permite usar los datos personales solo para el fin autorizado: sin spam ni venta a "
    "reclutadores. Del perfil se guardan solo login, nombre, empresa, blog, ubicación, fechas y "
    "contadores; nunca el correo del perfil. Sin token, 60 peticiones por hora por IP; con "
    "token (opcional), 5.000."
)
EMAILS_DISCLAIMER = (
    "El nombre de usuario se envía a GitHub (Microsoft, EE. UU.), que recibe una petición por "
    "repositorio (hasta 6). Se guardan solo los correos que el usuario puso como autor en sus "
    "repositorios propios (no forks), sin los de noreply, y el repositorio donde aparecen: nunca "
    "mensajes de commit ni correos de otras personas. Política de uso aceptable: solo para el "
    "fin autorizado, sin spam ni venta a reclutadores. Sin token, 60 peticiones por hora por IP."
)


def valid_login(raw: Any) -> str:
    login = raw.strip() if isinstance(raw, str) else ""
    if not LOGIN.fullmatch(login):
        raise SourceError("la entrada no es un usuario de GitHub válido")
    return login


def _name(value: Any) -> str | None:
    return text(value, 120)


def _github_profile_url(value: Any) -> str | None:
    url = https_url(value)
    return url if url and urlsplit(url).hostname == "github.com" else None


def profile_props(data: dict[str, Any], login: str) -> dict[str, Any]:
    """Propiedades permitidas del perfil (lista blanca); lo que falta o no es válido no sale."""
    blog = https_url(data.get("blog"))
    props = {
        "platform": "github",
        "login": login,
        "name": _name(data.get("name")),
        "company": text(data.get("company"), 120),
        "blog": blog,
        "location": text(data.get("location"), 120),
        "bio": text(data.get("bio"), MAX_BIO),
        "created_at": date(data.get("created_at")),
        "updated_at": date(data.get("updated_at")),
        "public_repos": count(data.get("public_repos")),
        "followers": count(data.get("followers")),
        "following": count(data.get("following")),
    }
    return {k: v for k, v in props.items() if v is not None}


def related(ctx: Any, props: dict[str, Any], data: dict[str, Any], login: str) -> list[Any]:
    out = []
    if name := props.get("name"):
        out.append(
            ctx.entity("rastro.Person", name, link_label="persona", properties={"full_name": name})
        )
    if (blog := props.get("blog")) and (host := domain_of(blog)):
        out.append(ctx.entity("rastro.Website", host, link_label="blog", properties={"url": blog}))
    if company := text(str(props.get("company", "")).lstrip("@ "), 120):
        out.append(
            ctx.entity(
                "rastro.Organization", company, link_label="empresa", properties={"name": company}
            )
        )
    if place := props.get("location"):
        out.append(
            ctx.entity("rastro.Location", place, link_label="ubicación", properties={"name": place})
        )
    if url := _github_profile_url(data.get("html_url")):
        out.append(
            ctx.entity(
                "rastro.SocialProfile",
                login,
                link_label="perfil de GitHub",
                properties={"platform": "github", "handle": login, "profile_url": url},
            )
        )
    return out


@transform(
    id="people.github.username",
    active=False,
    input=["rastro.Username", "rastro.Alias"],
    outputs=[
        "rastro.Username",
        "rastro.Alias",
        "rastro.Person",
        "rastro.Website",
        "rastro.Organization",
        "rastro.Location",
        "rastro.SocialProfile",
    ],
    version="1.0.0",
    source="GitHub",
    source_id="github",
    optional_api_key="github",
    display_name="Perfil público de GitHub",
    description=(
        "Nombre, empresa, blog, ubicación y fechas del perfil público de un usuario de GitHub. "
        "El token es opcional y solo sube el límite."
    ),
    personal_data=True,
    disclaimer=DISCLAIMER,
    rate_limit="1/s",
    cache_ttl=86400,
    transform_set="people.github",
)
async def username(entity: Any, ctx: Any) -> list[Any]:
    login = valid_login(entity.value)
    url = f"{API}/users/{quote(login, safe='')}"
    data = await get_json(
        ctx, url, source=SOURCE, label=LABEL, headers=api_headers(ctx, LABEL, HEADERS)
    )
    if data is None:
        ctx.log("info", "GitHub no conoce a ese usuario")
        return []
    if not isinstance(data, dict):
        raise SourceError("GitHub devolvió una respuesta inesperada")
    got = data.get("login")
    if not isinstance(got, str) or got.lower() != login.lower():
        raise SourceError("GitHub devolvió un perfil que no corresponde al usuario pedido")
    props = profile_props(data, got if LOGIN.fullmatch(got) else login)
    ctx.raw(dump(props), url)
    out = [ctx.entity(entity.type_id, entity.value.strip(), properties=props)]
    out += related(ctx, props, data, props["login"])
    ctx.log("info", f"perfil de GitHub con {len(out) - 1} datos relacionados")
    return out[: ctx.limit]


def _repos(data: Any, login: str) -> list[str]:
    """Nombres de los repos propios, sin forks, como mucho `MAX_REPOS` (ya vienen por push)."""
    if not isinstance(data, list):
        raise SourceError("GitHub devolvió una respuesta inesperada")
    names: list[str] = []
    for repo in data:
        if not isinstance(repo, dict) or repo.get("fork") is not False:
            continue
        name = repo.get("name")
        if not isinstance(name, str) or not REPO_NAME.fullmatch(name) or name in {".", ".."}:
            continue
        owner = repo.get("owner")
        if isinstance(owner, dict) and str(owner.get("login", "")).lower() != login.lower():
            continue
        names.append(name)
    return names[:MAX_REPOS]


def _author_email(commit: Any, login: str) -> str | None:
    """Correo de autor de un commit del usuario, o None si no es válido, es noreply o es ajeno."""
    if not isinstance(commit, dict):
        return None
    who = commit.get("author")
    if isinstance(who, dict) and str(who.get("login", "")).lower() != login.lower():
        return None
    inner = commit.get("commit")
    author = inner.get("author") if isinstance(inner, dict) else None
    mail = author.get("email") if isinstance(author, dict) else None
    if not isinstance(mail, str) or len(mail) > 254 or not EMAIL.fullmatch(mail.strip()):
        return None
    mail = mail.strip().lower()
    return None if mail.endswith("noreply.github.com") else mail


@transform(
    id="people.github.commit_emails",
    active=False,
    input="rastro.Username",
    outputs=["rastro.EmailAddress"],
    version="1.0.0",
    source="GitHub",
    source_id="github",
    optional_api_key="github",
    display_name="Correos de los commits de GitHub",
    description=(
        "Correos que el usuario usó como autor en sus repositorios propios (no forks, como mucho "
        "5), con el repositorio donde aparecen. Descarta los de noreply."
    ),
    personal_data=True,
    disclaimer=EMAILS_DISCLAIMER,
    rate_limit="1/s",
    cache_ttl=86400,
    transform_set="people.github",
)
async def commit_emails(entity: Any, ctx: Any) -> list[Any]:
    login = valid_login(entity.value)
    cap = max(0, min(int(ctx.limit), MAX_EMAILS))
    headers = api_headers(ctx, LABEL, HEADERS)
    owner = quote(login, safe="")
    listing = f"{API}/users/{owner}/repos"
    params = {"type": "owner", "sort": "pushed", "per_page": PAGE}
    data = await get_json(ctx, listing, source=SOURCE, label=LABEL, headers=headers, params=params)
    if data is None:
        ctx.log("info", "GitHub no conoce a ese usuario")
        return []
    found: dict[str, str] = {}
    for name in _repos(data, login):
        if len(found) >= cap:
            break
        commits = await get_json(
            ctx,
            f"{API}/repos/{owner}/{quote(name, safe='')}/commits",
            source=SOURCE,
            label=LABEL,
            headers=headers,
            params={"author": login, "per_page": PAGE},
            empty=(404, 409),
        )
        if commits is None:
            continue
        if not isinstance(commits, list):
            raise SourceError("GitHub devolvió una respuesta inesperada")
        for commit in commits:
            if len(found) < cap and (mail := _author_email(commit, login)):
                found.setdefault(mail, f"{login}/{name}")
    ctx.raw(dump([{"email": m, "seen_in": r} for m, r in found.items()]), listing)
    ctx.log("info", f"{len(found)} correos de autor en repositorios propios")
    return [
        ctx.entity(
            "rastro.EmailAddress", mail, link_label="autor de commits", properties={"seen_in": repo}
        )
        for mail, repo in found.items()
    ]
