"""Soporte de las pruebas adversariales TRX (F6 · E4): XML de cable, servidor falso, helpers."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from xml.sax.saxutils import escape, quoteattr

import httpx
import respx

from tests.conftest import Client
from tests.f6_e3_adv_support import MIB, TOKEN, URL, enable, launch_run, run_job
from tests.graph_api_helpers import state

__all__ = ["MIB", "TOKEN", "URL"]

BASE = "/api/admin/remote-servers"
SRV = "trx"
NAME = "Saluda"
TID = f"remote.{SRV}.saluda"
XML_HDR = {"content-type": "text/xml"}


def tdef(tid: str = "saluda", trx_name: str = NAME, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": tid,
        "trx_name": trx_name,
        "display_name": "Saluda",
        "description": "Prueba TRX",
        "input": ["rastro.Domain"],
        "outputs": ["rastro.Phrase"],
        "active": False,
        "personal_data": False,
        "settings": {},
        "timeout": 30,
    }
    base.update(over)
    return base


def ent(
    value: str | None = "hola",
    type_: str = "maltego.Phrase",
    weight: str | None = "100",
    fields: dict[str, str] | None = None,
    label: str | None = None,
    extra: str = "",
) -> str:
    """Una entidad TRX de respuesta, como texto XML."""
    parts = [f"<Entity Type={quoteattr(type_)}>"]
    if value is not None:
        parts.append(f"<Value>{escape(value)}</Value>")
    if weight is not None:
        parts.append(f"<Weight>{weight}</Weight>")
    fl = dict(fields or {})
    if label is not None:
        fl["link#maltego.link.label"] = label
    if fl:
        parts.append("<AdditionalFields>")
        for k, v in fl.items():
            parts.append(
                f"<Field Name={quoteattr(k)} DisplayName={quoteattr(k)}>{escape(v)}</Field>"
            )
        parts.append("</AdditionalFields>")
    parts.append(extra + "</Entity>")
    return "".join(parts)


def ui(kind: str, text: str) -> str:
    return f"<UIMessage MessageType={quoteattr(kind)}>{escape(text)}</UIMessage>"


def doc(*ents: str, msgs: tuple[str, ...] = (), pre: str = "", post: str = "") -> bytes:
    """Documento TRX de respuesta completo."""
    body = (
        f"{pre}<MaltegoMessage><MaltegoTransformResponseMessage><Entities>{''.join(ents)}</Entities>"
        f"<UIMessages>{''.join(msgs)}</UIMessages>"
        f"</MaltegoTransformResponseMessage></MaltegoMessage>{post}"
    )
    return body.encode()


def exception_doc(*texts: str) -> bytes:
    items = "".join(f"<Exception>{escape(t)}</Exception>" for t in texts)
    return (
        "<MaltegoMessage><MaltegoTransformExceptionMessage>"
        f"<Exceptions>{items}</Exceptions></MaltegoTransformExceptionMessage></MaltegoMessage>"
    ).encode()


def xml_resp(content: bytes | str, status: int = 200, **headers: str) -> httpx.Response:
    raw = content.encode() if isinstance(content, str) else content
    return httpx.Response(status, content=raw, headers={**XML_HDR, **headers})


@contextmanager
def trx_remote() -> Iterator[respx.MockRouter]:
    """Servidor TRX falso: sin manifiesto (no existe en TRX)."""
    with respx.mock(assert_all_called=False) as mock:
        yield mock


def run_route(mock: respx.MockRouter, trx_name: str = NAME) -> respx.Route:
    return mock.post(f"{URL}/run/{trx_name}")


async def add_trx(admin: Client, name: str = SRV, **over: Any) -> httpx.Response:
    body: dict[str, Any] = {"name": name, "kind": "trx", "url": URL, "token": TOKEN}
    body.update(over)
    body = {k: v for k, v in body.items() if v is not ...}
    return await admin.post(BASE, json=body)


async def new_trx(admin: Client, name: str = SRV, **over: Any) -> str:
    r = await add_trx(admin, name, **over)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def put_transforms(admin: Client, sid: str, transforms: Any) -> httpx.Response:
    return await admin.put(f"{BASE}/{sid}/transforms", json={"transforms": transforms})


async def trx_ready(
    admin: Client, transforms: list[dict[str, Any]] | None = None, name: str = SRV, **over: Any
) -> str:
    """Alta + lista escrita + transforms activados; devuelve el id del servidor."""
    sid = await new_trx(admin, name, **over)
    tds = transforms if transforms is not None else [tdef()]
    r = await put_transforms(admin, sid, tds)
    assert r.status_code == 200, r.text
    for t in tds:
        await enable(admin, f"remote.{name}.{t['id']}")
    return sid


async def go(
    admin: Client,
    mock: respx.MockRouter,
    resp: Any,
    tid: str = TID,
    trx_name: str = NAME,
    **kw: Any,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Fija la respuesta de `/run/<trx_name>`, lanza y ejecuta; devuelve (estado, job, run)."""
    route = run_route(mock, trx_name)
    if isinstance(resp, httpx.Response):
        route.mock(return_value=resp)
    elif isinstance(resp, (bytes, str)):
        route.mock(return_value=xml_resp(resp))
    else:
        route.mock(side_effect=resp)
    _, job, r = await launch_run(admin, tid, **kw)
    assert r.status_code == 202, r.text
    status = await run_job(job)
    run = (await admin.get(f"/api/runs/{r.json()['id']}")).json()
    return str(status), run["jobs"][0], run


async def go_graph(
    admin: Client, mock: respx.MockRouter, resp: Any, **kw: Any
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Como `go`, pero devuelve también las entidades del grafo."""
    gid, job, r = await launch_run(admin, TID, **kw)
    assert r.status_code == 202, r.text
    run_route(mock).mock(return_value=resp if isinstance(resp, httpx.Response) else xml_resp(resp))
    await run_job(job)
    run = (await admin.get(f"/api/runs/{r.json()['id']}")).json()
    return run["jobs"][0], (await state(admin, gid))["entities"]


def safe_error(job: dict[str, Any]) -> None:
    """El job falló con un texto acotado, sin traza ni token."""
    assert job["status"] == "error", job
    assert job["error"] and len(job["error"]) <= 500
    assert "Traceback" not in job["error"] and TOKEN not in job["error"]
    assert job["results"] == 0


def blob(*parts: Any) -> str:
    return " ".join(json.dumps(p, default=str) if not isinstance(p, str) else p for p in parts)


async def listed_ids(admin: Client) -> set[str]:
    r = await admin.get("/api/admin/transforms")
    assert r.status_code == 200, r.text
    body = r.json()
    items = body["transforms"] if isinstance(body, dict) else body
    return {t["id"] for t in items if t["id"].startswith("remote.")}
