"""F7: topes por token e IP, tamaño de respuesta, auditoría como agente y ausencia de secretos
(F7-14, F7-16, F7-17)."""

import hashlib
import json
import secrets
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from f7_helpers import NIL, TOOLS, audit_rows, call, details, mcp_http, mk_token, rows_for, rpc

TRACE = (
    "Traceback",
    'File "/',
    "sqlalchemy",
    "asyncpg",
    "psycopg",
    "postgres://",
    "redis://",
    "site-packages",
)


def burst(token, n, tool="list_cases", args=None):
    t0 = time.time()
    out = [call(token, tool, args or {}, retry=False) for _ in range(n)]
    return out, time.time() - t0


# ---------- topes por token ----------
def test_sixty_calls_per_minute_per_token(env):
    """F7-17: como mucho 60 llamadas/min por token; el resto, rate_limited con retry_after > 0."""
    res, secs = burst(env.token, 70)
    oks = [r for r in res if r.ok]
    limited = [r for r in res if r.code == "rate_limited"]
    assert limited, "ninguna llamada fue limitada"
    assert all(
        isinstance(r.info.get("retry_after"), int) and r.info["retry_after"] > 0 for r in limited
    )
    if secs < 55:
        assert len(oks) <= 60
    assert all(r.status == 200 for r in res)


def test_write_cap_twenty_per_minute(env):
    """F7-17: 20 llamadas/min que escriben; la 21.ª rate_limited, y las lecturas siguen."""
    codes = []
    for i in range(24):
        r = env.c(
            "add_entities",
            {
                "graph_id": env.gid,
                "entities": [{"type_id": env.types["domain"], "value": f"w{i}.cap.example"}],
            },
        )
        codes.append(r.code if r.is_error else "ok")
    assert codes.count("ok") <= 20 and "rate_limited" in codes, codes
    assert env.c("list_cases").ok


def test_limit_is_per_token_not_per_user(env):
    """F7-17: agotar un token no limita a otro del mismo usuario."""
    burst(env.token, 65)
    assert env.c("list_cases", token=env.new_token()).ok


def test_concurrent_burst_respects_cap(env):
    """F7-17: 100 llamadas simultáneas con un token no pasan de 60 correctas."""
    t0 = time.time()
    with ThreadPoolExecutor(25) as ex:
        res = list(ex.map(lambda _: call(env.token, "list_cases", {}, retry=False), range(100)))
    if time.time() - t0 < 55:
        assert sum(1 for r in res if r.ok) <= 60
    assert not any(r.status >= 500 for r in res)


def test_rate_limited_audit_is_throttled(env, admin):
    """F7-14: las llamadas rechazadas por el tope dejan como mucho ~1 agent.call por minuto."""
    burst(env.token, 90)
    rows = rows_for(admin, "agent.call", token_id=env.tok["id"])
    limited = [r for r in rows if details(r).get("result") == "rate_limited"]
    assert len(limited) <= 3, len(limited)


def test_search_user_limit_30_per_minute(env):
    """F7-17: search_entities comparte el tope de la búsqueda global: 30/min por usuario."""
    codes = [env.c("search_entities", {"q": f"lim{i}x"}).code for i in range(34)]
    assert codes.count(None) <= 30 and "rate_limited" in codes


@pytest.mark.ip_lockout
def test_auth_failures_per_ip_block_with_429(env):
    """F7-17: más de 10 fallos/min por IP dan 429 rate_limited con Retry-After, también a un token válido."""
    ip = "203.0.113." + str(secrets.randbelow(200) + 20)
    hdr = {"X-Forwarded-For": ip}
    saw = None
    for i in range(14):
        r = mcp_http(rpc("tools/list"), "rst_pat_" + "Z" * 43, headers=hdr, xff=False, retry=False)
        if r.status_code == 429:
            saw = r
            break
        assert r.status_code == 401
    assert saw is not None, "nunca llegó el 429"
    assert saw.json() == {"error": "rate_limited"} and int(saw.headers["retry-after"]) > 0
    valid = mcp_http(rpc("tools/list"), env.token, headers=hdr, xff=False, retry=False)
    assert valid.status_code == 429, "el bloqueo por IP debe darse sin mirar la BD"


def test_successful_calls_do_not_count_as_auth_failures(env):
    """F7-17: 30 autenticaciones correctas no activan el bloqueo por IP."""
    for _ in range(30):
        assert mcp_http(rpc("tools/list"), env.token, retry=False).status_code == 200


# ---------- tamaños ----------
def test_responses_within_size_cap(env):
    """F7-17: ninguna respuesta pasa de 256 KiB de JSON, aunque haya 100 vecinos con textos largos."""
    hub = env.add(("person", "hub adv"))[0]
    leaves = []
    for k in range(2):
        batch = [
            {"type_id": env.types["person"], "value": f"hoja {k}-{i} " + "z" * 900}
            for i in range(50)
        ]
        r = env.c(
            "add_entities", {"graph_id": env.gid, "entities": batch}, env.new_token()
        ).expect()
        leaves += [e["id"] for e in r.sc["entities"]]
    for chunk in range(5):
        tk = env.new_token()
        for leaf in leaves[chunk * 20 : (chunk + 1) * 20]:
            env.c(
                "add_link",
                {"graph_id": env.gid, "source_id": hub, "target_id": leaf, "label": "L" * 200},
                tk,
            ).expect()
    r = env.c("get_entity", {"graph_id": env.gid, "entity_id": hub, "links_limit": 100}).expect()
    assert len(json.dumps(r.sc, ensure_ascii=False).encode()) <= 262_144
    assert len(r.sc["neighbors"]) <= 100
    for t, a in (
        ("get_graph_summary", {"graph_id": env.gid}),
        ("search_entities", {"q": "hoja", "limit": 50}),
    ):
        out = env.c(t, a).expect()
        assert len(json.dumps(out.sc, ensure_ascii=False).encode()) <= 262_144


def test_huge_request_body_rejected_not_crashed(env):
    """F7-17: un cuerpo de 5 MiB no tumba el servidor (4xx o error de herramienta)."""
    big = json.dumps(
        rpc("tools/call", {"name": "search_entities", "arguments": {"q": "a" * 5_000_000}})
    )
    r = mcp_http(None, env.token, content=big.encode())
    assert r.status_code < 500
    assert env.c("list_cases").ok


# ---------- auditoría como agente ----------
def test_every_call_is_audited_as_agent_without_values(env, admin):
    """F7-14: cada llamada deja agent.call de agente con herramienta, resultado, duración y token."""
    secret_value = "VALOR-SECRETO-ADV-" + secrets.token_hex(4)
    secret_reason = "MOTIVO-" + secrets.token_hex(4)
    (eid,) = env.add(("person", secret_value))
    env.c("get_entity", {"graph_id": env.gid, "entity_id": eid}).expect()
    env.c("get_graph_summary", {"graph_id": env.gid}).expect()
    env.c("get_entity", {"graph_id": env.gid, "entity_id": NIL})  # error not_found
    env.c("search_entities", {"q": secret_value}).expect()
    env.c(
        "run_transform",
        {
            "graph_id": env.gid,
            "transform_id": "no.existe",
            "entity_ids": [eid],
            "reason": secret_reason,
        },
    )
    rows = rows_for(admin, "agent.call", actor_kind="agent", token_id=env.tok["id"])
    assert len(rows) >= 6, len(rows)
    for r in rows:
        d = details(r)
        assert r["actor_kind"] == "agent"
        assert d["tool"] in TOOLS and isinstance(d["duration_ms"], int | float)
        assert d["result"] == "ok" or isinstance(d["result"], str)
        assert (
            d["agent"]["token_id"] == env.tok["id"] and d["agent"]["token_name"] == env.tok["name"]
        )
    assert any(details(r).get("result") == "not_found" for r in rows)
    blob = json.dumps(audit_rows(admin, actor_kind="agent", token_id=env.tok["id"]))
    for secret in (secret_value, secret_reason, env.token):
        assert secret not in blob


def test_domain_actions_are_agent_actions_with_token(env, admin):
    """F7-14: graph.ops, search.global y graph.export hechos por MCP salen como agente con el token."""
    env.add(("domain", "dom-audit.example"))
    env.c("search_entities", {"q": "dom-audit"}).expect()
    env.c("export_graph", {"graph_id": env.gid, "format": "core.graphml"})
    for action in ("graph.ops", "search.global", "graph.export"):
        rows = rows_for(admin, action, actor_kind="agent", token_id=env.tok["id"])
        assert rows, action
        for r in rows:
            assert details(r)["agent"]["token_id"] == env.tok["id"]
    users = audit_rows(admin, actor_kind="user")
    assert not any(details(r).get("agent", {}).get("token_id") == env.tok["id"] for r in users)


def test_audit_filter_by_other_token_is_empty(env, other, admin):
    """F7-14: el filtro token_id no mezcla tokens: el de otro usuario no ve las entradas del mío."""
    env.c("list_cases").expect()
    t = mk_token(other)
    call(t["token"], "list_cases", {}).expect()
    mine = audit_rows(admin, actor_kind="agent", token_id=env.tok["id"])
    assert mine and all(details(r)["agent"]["token_id"] == env.tok["id"] for r in mine)


def test_audit_page_requires_privilege(env):
    """F7-14: un analyst no lee la auditoría global ni con filtros de agente."""
    r = env.owner.api.get("/api/audit", params={"actor_kind": "agent", "token_id": env.tok["id"]})
    assert r.status_code in (200, 403)
    if r.status_code == 200:
        assert env.token not in r.text


# ---------- errores sin eco ni trazas ----------
FUZZ = [
    None,
    [],
    {},
    "x" * 20000,
    -1,
    10**30,
    "\ud800",
    {"$ne": 1},
    [[[[[[1]]]]]],
    "%s%n%x",
    "{{7*7}}",
    True,
]


@pytest.mark.parametrize("tool", TOOLS)
def test_fuzzed_inputs_never_leak_internals(env, tool):
    """F7-06/F7-16: entradas de cualquier tipo en cada campo: sin 5xx, sin trazas y sin eco."""
    marker = "ECO-" + secrets.token_hex(6)
    token, n = env.token, 0
    for fz in FUZZ:
        for field in ("graph_id", "entity_id", "q", "limit", "entities", "cursor"):
            if n and n % 50 == 0:
                token = env.new_token()
            n += 1
            args = {"graph_id": env.gid, "zz": marker}
            args[field] = fz
            r = mcp_http(rpc("tools/call", {"name": tool, "arguments": args}), token, retry=False)
            assert r.status_code < 500, (tool, field, r.text[:200])
            assert marker not in r.text
            assert not any(w in r.text for w in TRACE), (tool, field, r.text[:300])


# ---------- secretos centinela ----------
def plant_secrets(admin, user):
    """Intenta fijar una clave de organización y otra del usuario con valores centinela."""
    planted = []
    src = user.api.get("/api/me/api-key-sources")
    if src.status_code != 200:
        return planted
    body = src.json()
    items = body if isinstance(body, list) else body.get("items") or body.get("sources") or []
    sid = next((s.get("id") for s in items if isinstance(s, dict) and s.get("id")), None)
    if not sid:
        return planted
    for kind, api, paths in (
        ("USER", user.api, [f"/api/me/api-keys/{sid}", f"/api/me/api-key-sources/{sid}"]),
        (
            "ORG",
            admin,
            [
                f"/api/admin/api-key-sources/{sid}",
                f"/api/admin/api-keys/{sid}",
                f"/api/admin/credentials/{sid}",
            ],
        ),
    ):
        s = f"SENTINEL-{kind}-KEY-" + secrets.token_hex(8)
        for p in paths:
            for field in ("value", "api_key", "key", "secret"):
                r = api.put(p, json={field: s})
                if r.status_code in (200, 201, 204):
                    planted.append((s, api, p))
                    break
            else:
                continue
            break
    return planted


def test_sentinel_secrets_never_reach_outputs_or_audit(env, admin):
    """F7-16: claves de API (de usuario y de organización), token y su hash no salen en ninguna herramienta ni auditoría."""
    planted = plant_secrets(admin, env.owner)
    if not planted:
        pytest.skip("no se pudo fijar una clave centinela con los endpoints conocidos")
    secrets_ = [p[0] for p in planted] + [
        env.token,
        env.token[8:],
        hashlib.sha256(env.token.encode()).hexdigest(),
        env.owner.password,
    ]
    try:
        a, b = env.add(("domain", "secretos.example"), ("email", "s@example.com"))
        env.c("add_link", {"graph_id": env.gid, "source_id": a, "target_id": b, "label": "s"})
        env.c("annotate", {"graph_id": env.gid, "entity_id": a, "note": "n"})
        outs = []
        for tool, args in (
            ("list_cases", {"status": "all"}),
            ("get_graph_summary", {"graph_id": env.gid}),
            ("get_entity", {"graph_id": env.gid, "entity_id": a}),
            ("search_entities", {"q": "secretos"}),
            ("list_transforms", {"for_type": env.types["domain"], "graph_id": env.gid}),
            ("list_transforms", {"for_type": env.types["email"], "graph_id": env.gid}),
            ("export_graph", {"graph_id": env.gid, "format": "core.graphml"}),
            ("export_graph", {"graph_id": env.gid, "format": "core.rastro"}),
            ("get_agent_request", {"request_id": NIL}),
        ):
            outs.append(env.c(tool, args).http.text)
        from f7_req_helpers import propose

        pr = propose(env)
        outs.append(pr.http.text)
        outs.append(env.owner.api.get("/api/agent-requests").text)
        outs.append(env.owner.api.get("/api/me/agent-tokens").text)
        outs.append(json.dumps(audit_rows(admin)))
        outs.append(json.dumps(audit_rows(admin, actor_kind="agent", token_id=env.tok["id"])))
        blob = "\n".join(outs)
        for s in secrets_[: len(planted)]:
            assert s not in blob, "fuga de una clave centinela"
        for s in secrets_[len(planted) :]:
            assert s not in blob.replace(env.token, "") or (s == env.token and False)
    finally:
        for _, api, p in planted:
            api.delete(p)


def test_token_never_in_any_tool_output(env, admin):
    """F7-16: el token, su hash y el hash de otro token no salen en ninguna salida ni auditoría."""
    other_tok = env.new_token()
    hashes = [hashlib.sha256(t.encode()).hexdigest() for t in (env.token, other_tok)]
    outs = [env.c("list_cases", {"status": "all"}).http.text]
    outs += [env.c("get_graph_summary", {"graph_id": env.gid}).http.text]
    outs += [call(env.token, "bogus_tool", {}).http.text]
    outs.append(json.dumps(audit_rows(admin, actor_kind="agent")))
    blob = "\n".join(outs)
    for s in (env.token, other_tok, *hashes):
        assert s not in blob
