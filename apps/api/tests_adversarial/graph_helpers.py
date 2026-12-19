"""Utilidades de las pruebas adversariales del grafo F1 (caja negra, solo contrato F1.md)."""

import copy
import os
import secrets
import time
import uuid

from helpers import CSRF, Api, client

NIL = "00000000-0000-0000-0000-000000000000"


def uuid7() -> str:
    ms = int(time.time() * 1000)
    b = bytearray(ms.to_bytes(6, "big") + secrets.token_bytes(10))
    b[6] = (b[6] & 0x0F) | 0x70
    b[8] = (b[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes=bytes(b)))


def ent(tmp, type_id, value, **kw):
    d = {"tmp_id": tmp, "type_id": type_id, "value": value}
    d.update(kw)
    return d


def lnk(tmp, source, target, **kw):
    d = {"tmp_id": tmp, "source_id": source, "target_id": target}
    d.update(kw)
    return d


def op(type_, payload, op_id=None):
    return {"op_id": op_id or uuid7(), "type": type_, "payload": payload}


def add_ents(*entities, op_id=None):
    return op("add_entities", {"entities": list(entities)}, op_id)


def add_links(*links, op_id=None):
    return op("add_links", {"links": list(links)}, op_id)


def upd(eid, **set_):
    return op("update_entity", {"id": eid, "set": set_})


def delete(entity_ids=(), link_ids=()):
    return op("delete", {"entity_ids": list(entity_ids), "link_ids": list(link_ids)})


def move(*positions):
    return op("move", {"positions": [{"id": i, "x": x, "y": y} for i, x, y in positions]})


def apply_effects(entities: dict, links: dict, effects: list) -> None:
    """Cliente de referencia: aplica `effects` tal cual (F1.md §3.2)."""
    for e in effects:
        k = e["kind"]
        if k == "entity_upsert":
            entities[e["entity"]["id"]] = copy.deepcopy(e["entity"])
        elif k == "entity_move":
            entities[e["id"]] = {**entities[e["id"]], "x": e["x"], "y": e["y"]}
        elif k == "entity_delete":
            entities.pop(e["id"], None)
        elif k == "link_upsert":
            links[e["link"]["id"]] = copy.deepcopy(e["link"])
        elif k == "link_delete":
            links.pop(e["id"], None)


def effects_of(res, kind):
    return [e for e in res["effects"] if e["kind"] == kind]


class G:
    """Un grafo de prueba visto por un usuario (por defecto, el owner)."""

    def __init__(self, api: Api, case_id: str, gid: str):
        self.api, self.case_id, self.gid = api, case_id, gid
        self.path = f"/api/graphs/{gid}"
        self.version = 0

    def as_(self, api: Api) -> "G":
        g = G(api, self.case_id, self.gid)
        g.version = self.version
        return g

    # --- lectura ---
    def state(self, api=None):
        r = (api or self.api).get(f"{self.path}/state")
        assert r.status_code == 200, r.text
        return r.json()

    def ents(self):
        return {e["id"]: e for e in self.state()["entities"]}

    def links(self):
        return {x["id"]: x for x in self.state()["links"]}

    def committed(self, since=0, limit=5000):
        out, v = [], since
        while True:
            r = self.api.get(f"{self.path}/ops", params={"since": v, "limit": limit})
            assert r.status_code == 200, r.text
            b = r.json()
            out += b["ops"]
            if not b["ops"] or b["version"] == v:
                return out, b["version"]
            v = b["version"]
            # `more`: la página se cortó (por número o, con ops grandes, por bytes)
            if not b.get("more", len(b["ops"]) >= limit):
                return out, v

    def version_now(self):
        return self.state()["version"]

    # --- escritura ---
    def post(self, ops, base=None, api=None, **kw):
        if base is None:
            base = self.version_now()
        body = {"base_version": base, "ops": ops}
        return (api or self.api).post(self.path + "/ops", json=body, **kw)

    def ok(self, ops, base=None, **kw):
        """POST que debe dar 200; devuelve el cuerpo y actualiza la versión conocida."""
        r = self.post(ops, base=base, **kw)
        assert r.status_code == 200, f"{r.status_code}: {r.text[:600]}"
        body = r.json()
        self.version = body["version"]
        return body

    def add(self, *entities, base=None):
        """Altas; devuelve {tmp_id: id definitivo} y el cuerpo."""
        body = self.ok([add_ents(*entities)], base=base)
        return id_map(body["results"][0]), body

    def err(self, ops, status=422, base=None, **kw):
        r = self.post(ops, base=base, **kw)
        assert r.status_code == status, f"{r.status_code}: {r.text[:600]}"
        return r.json()

    def one(self, o, base=None):
        return self.ok([o], base=base)["results"][0]


def id_map(result):
    return {e["tmp_id"]: e["id"] for e in result["effects"] if e["kind"] == "id_map"}


def merged_flag(result, tmp):
    for e in result["effects"]:
        if e["kind"] == "id_map" and e["tmp_id"] == tmp:
            return e["merged"]
    return None


def errtypes(body):
    d = body.get("detail")
    assert isinstance(d, list), body
    return [x.get("type") for x in d]


def replay(g: G):
    """Reconstruye (entidades, enlaces) reproduciendo los effects de GET /ops?since=0."""
    ops, _ = g.committed(0)
    es, ls = {}, {}
    for o in ops:
        apply_effects(es, ls, o["effects"])
    return es, ls, ops


def set_cookie_api(cookie) -> Api:
    return Api(cookie)


def raw_post(api: Api, path, content, headers=None, **kw):
    h = dict(CSRF)
    if api.cookie:
        h["Cookie"] = f"rastro_session={api.cookie}"
    h["Content-Type"] = "application/json"
    h.update(headers or {})
    return client().post(path, content=content, headers=h, **kw)


CATALOG_CACHE = {}


def catalog(api: Api):
    if not CATALOG_CACHE:
        r = api.get("/api/catalog/entity-types")
        assert r.status_code == 200, r.text
        CATALOG_CACHE.update({t["id"]: t for t in r.json()["types"]})
    return CATALOG_CACHE


BASE_URL = os.environ.get("RASTRO_TEST_BASE_URL", "http://localhost:8000").rstrip("/")
