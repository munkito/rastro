"""Utilidades de las pruebas adversariales de F3b (solo contrato `docs/api/F3b.md`)."""

import json

from helpers import COOKIE, CSRF, Api, client

CANARY = "CANARY-9f3a7c1e-NOECO"


def prefs_path(gid):
    return f"/api/graphs/{gid}/prefs"


def put_prefs(api: Api, gid, body, **kw):
    return api.put(prefs_path(gid), json=body, **kw)


def get_prefs(api: Api, gid, **kw):
    return api.get(prefs_path(gid), **kw)


def raw_put(api: Api, gid, content, headers=None, ctype="application/json"):
    """PUT con el cuerpo tal cual (bytes o str), sin pasar por el serializador de httpx."""
    h = dict(CSRF)
    if api.cookie:
        h["Cookie"] = f"{COOKIE}={api.cookie}"
    if ctype:
        h["Content-Type"] = ctype
    h.update(headers or {})
    return client().put(prefs_path(gid), content=content, headers=h)


def nested(depth, leaf=1):
    """Objeto JSON anidado `depth` niveles (como texto)."""
    return '{"a":' * depth + json.dumps(leaf) + "}" * depth


def flt(name="Solo IPs", **extra):
    d = {"name": name, "filter": {"mode": "and", "conds": []}}
    d.update(extra)
    return d


def view(name="Riesgo", **extra):
    d = {"name": name, "property": "risk", "scale": "log", "size": True, "color": True}
    d.update(extra)
    return d


def no_echo(resp, *needles):
    for n in (CANARY, *needles):
        assert n not in resp.text, f"eco de la entrada en {resp.status_code}: {resp.text[:300]}"


def search(api: Api, q, **kw):
    return api.get("/api/search", params={"q": q}, **kw)


def hits(resp):
    assert resp.status_code == 200, f"{resp.status_code}: {resp.text[:300]}"
    return resp.json()["results"]


def values(resp):
    return [r["value"] for r in hits(resp)]


def search_audit(admin, username):
    """Entradas `search.global` del usuario (más recientes primero)."""
    r = admin.get("/api/audit", params={"actor": username, "action": "search.global", "limit": 500})
    assert r.status_code == 200, r.text
    return r.json()
