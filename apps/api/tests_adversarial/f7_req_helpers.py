"""Ayudas de las pruebas de aprobaciones de F7 (solicitudes del agente)."""

import pytest
from f7_helpers import call, pick_transform


def approve(user, rid, **kw):
    return user.api.post(f"/api/agent-requests/{rid}/approve", **kw)


def reject(user, rid, **kw):
    return user.api.post(f"/api/agent-requests/{rid}/reject", **kw)


def get_req(user, rid):
    return user.api.get(f"/api/agent-requests/{rid}")


def pending_count(user):
    r = user.api.get("/api/agent-requests")
    assert r.status_code == 200, r.text
    return r.json()["pending"]


def prepare(env):
    """Una entidad dominio y un correo en el grafo, y el transform que trata datos personales."""
    if getattr(env, "dom", None):
        return env
    env.dom, env.mail = env.seed_rest(("domain", "example.com"), ("email", "ana@example.com"))
    pd = pick_transform(env, "domain", lambda t: "personal_data" in t["approval_reasons"])
    if pd is None:
        pd = pick_transform(env, "email", lambda t: "personal_data" in t["approval_reasons"])
        env.pd_entity = env.mail
    else:
        env.pd_entity = env.dom
    env.pd = pd
    env.auto = pick_transform(env, "domain", lambda t: not t["needs_approval"])
    return env


def propose(env, token=None, reason="adv", entity=None, **over):
    """run_transform que debe pedir aprobación (datos personales)."""
    prepare(env)
    if env.pd is None:
        pytest.skip("no hay un transform con personal_data en el catálogo")
    args = {
        "graph_id": env.gid,
        "transform_id": env.pd["id"],
        "entity_ids": [entity or env.pd_entity],
        "reason": reason,
    }
    args.update(over)
    return call(token or env.token, "run_transform", args)


def pending(env, token=None, **kw):
    r = propose(env, token, **kw).expect()
    assert r.sc["status"] == "pending_approval", r.sc
    return r.sc["request_id"]


def notifications(user):
    r = user.api.get("/api/notifications")
    assert r.status_code == 200, r.text
    b = r.json()
    items = b if isinstance(b, list) else b.get("items", [])
    return [n for n in items if n.get("kind") == "agent_request"]
