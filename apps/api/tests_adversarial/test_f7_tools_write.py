"""F7: herramientas MCP que escriben, exportan y acceso por caso (F7-03, F7-06, F7-07, F7-17, F7-18, F7-14)."""

import base64
import hashlib
import json
import uuid

import pytest
from f7_helpers import NIL, WRITE_TOOLS, call, mk_token, rows_for


def ent(env, key, value, **extra):
    return {"type_id": env.types[key], "value": value, **extra}


def add(env, entities, token=None, **extra):
    return env.c("add_entities", {"graph_id": env.gid, "entities": entities, **extra}, token)


def write_args(env, tool, eid=NIL):
    return {
        "run_transform": {
            "graph_id": env.gid,
            "transform_id": "core.dns.domain_to_ipv4",
            "entity_ids": [eid],
        },
        "run_machine": {"graph_id": env.gid, "machine_ref": "x", "entity_ids": [eid]},
        "add_entities": {"graph_id": env.gid, "entities": [ent(env, "domain", "scope.example")]},
        "add_link": {"graph_id": env.gid, "source_id": eid, "target_id": eid},
        "annotate": {"graph_id": env.gid, "entity_id": eid, "note": "x"},
    }[tool]


# ---------- alcance y acceso ----------
@pytest.mark.parametrize("tool", WRITE_TOOLS)
def test_read_token_cannot_write_and_changes_nothing(env, tool):
    """F7-03: un token read da scope_insufficient en toda herramienta que escribe, sin tocar el grafo."""
    v = env.summary()["version"]
    r = env.c(tool, write_args(env, tool), env.rtoken)
    assert r.code == "scope_insufficient", r.http.text[:300]
    assert env.summary()["version"] == v


@pytest.mark.parametrize("tool", WRITE_TOOLS)
def test_write_with_access_off_is_agent_access_disabled(env, tool):
    """F7-03: con agent_access apagado, las que escriben dan agent_access_disabled (a un miembro)."""
    (eid,) = env.add(("domain", "off.example"))
    env.set_access(False)
    v = env.owner.api.get(f"/api/graphs/{env.gid}/state").json()["version"]
    r = env.c(tool, write_args(env, tool, eid))
    assert r.code == "agent_access_disabled", r.http.text[:300]
    assert env.owner.api.get(f"/api/graphs/{env.gid}/state").json()["version"] == v


@pytest.mark.parametrize("tool", WRITE_TOOLS)
def test_write_by_non_member_is_not_found(env, other, tool):
    """F7-03: quien no es miembro recibe not_found (nunca agent_access_disabled ni forbidden)."""
    t = mk_token(other)["token"]
    r = call(t, tool, write_args(env, tool))
    assert r.code == "not_found", r.http.text[:300]


def test_access_off_hides_reads_and_toggle_is_instant(env):
    """F7-03: apagar el acceso oculta el caso en toda lectura; encenderlo lo devuelve al instante."""
    (eid,) = env.add(("domain", "toggle.example"))
    reads = [
        ("get_graph_summary", {"graph_id": env.gid}),
        ("get_entity", {"graph_id": env.gid, "entity_id": eid}),
        ("list_transforms", {"for_type": env.types["domain"], "graph_id": env.gid}),
        ("export_graph", {"graph_id": env.gid, "format": "core.graphml"}),
    ]
    env.set_access(False)
    ids = [c["id"] for c in env.c("list_cases", {"status": "all"}).expect().sc["cases"]]
    assert env.cid not in ids
    for tool, a in reads:
        assert env.c(tool, a).code == "not_found", tool
    env.set_access(True)
    for tool, a in reads:
        assert env.c(tool, a).ok, tool


def test_only_owner_can_toggle_agent_access(env, make_user):
    """F7-03: un editor del caso no puede encender el acceso (403) y el MCP sigue sin verlo."""
    from helpers import add_member

    env.set_access(False)
    ed = make_user("analyst")
    add_member(env.owner.api, env.cid, ed.id, "editor")
    r = ed.api.patch(f"/api/cases/{env.cid}", json={"agent_access": True})
    assert r.status_code == 403
    assert call(mk_token(ed)["token"], "get_graph_summary", {"graph_id": env.gid}).code in (
        "not_found",
        "agent_access_disabled",
    )


def test_viewer_member_cannot_write_but_can_export(env, make_user):
    """F7-03/F7-18: un viewer del caso lee y exporta (F4a.md §1: exportar depende del rol global
    `analyst`/`admin`, no del rol en el caso), pero escribir da forbidden."""
    from helpers import add_member

    v = make_user("analyst")
    add_member(env.owner.api, env.cid, v.id, "viewer")
    t = mk_token(v)["token"]
    assert call(t, "get_graph_summary", {"graph_id": env.gid}).ok
    r = call(
        t, "add_entities", {"graph_id": env.gid, "entities": [ent(env, "domain", "v.example")]}
    )
    assert r.code == "forbidden"
    assert call(t, "export_graph", {"graph_id": env.gid, "format": "core.graphml"}).ok


def test_closed_case_blocks_writes(env):
    """F7-06: un caso cerrado no admite escrituras del agente (case_closed)."""
    r = env.owner.api.post(f"/api/cases/{env.cid}/close")
    if r.status_code not in (200, 204):
        pytest.skip(f"no se pudo cerrar el caso: {r.status_code}")
    out = add(env, [ent(env, "domain", "cerrado.example")])
    assert out.code in ("case_closed", "legal_basis_required"), out.http.text[:300]


# ---------- add_entities ----------
@pytest.mark.parametrize(
    "ents",
    [
        [],
        [{"type_id": "x"}],
        [{"value": "a.example"}],
        ["a.example"],
        [{"type_id": 5, "value": "a"}],
        [{"type_id": "rastro.Domain", "value": ""}],
        [{"type_id": "rastro.Domain", "value": "v" * 1001}],
        [{"type_id": "rastro.Domain", "value": "a.example", "extra": 1}],
        [{"type_id": "rastro.Domain", "value": "a.example", "properties": {"k": {"nested": 1}}}],
        [{"type_id": "rastro.Domain", "value": "a.example", "properties": {"k": [1]}}],
        [
            {
                "type_id": "rastro.Domain",
                "value": "a.example",
                "properties": {f"k{i}": "v" for i in range(51)},
            }
        ],
        [{"type_id": "rastro.Domain", "value": "a.example", "properties": {"k": "v" * 1001}}],
        None,
        "a.example",
        {"a": 1},
    ],
)
def test_add_entities_invalid_shapes(env, ents):
    """F7-06: altas mal formadas dan invalid_input y no añaden nada."""
    r = env.c("add_entities", {"graph_id": env.gid, "entities": ents})
    assert r.code in ("invalid_input", "unknown_type"), r.http.text[:300]
    assert env.summary()["entity_count"] == 0


def test_add_entities_cap_500_and_501(env):
    """F7-17: 500 altas valen; 501 dan invalid_input."""
    many = [ent(env, "domain", f"d{i}.adv.example") for i in range(501)]
    assert add(env, many).code == "invalid_input"
    assert env.summary()["entity_count"] == 0
    r = add(env, many[:500]).expect()
    assert len(r.sc["entities"]) == 500
    assert env.summary()["entity_count"] == 500


def test_add_entities_atomic_unknown_type_reports_index(env):
    """F7-06/F7-07: un tipo desconocido en la tercera no añade ninguna y da su índice."""
    batch = [
        ent(env, "domain", "uno.example"),
        ent(env, "domain", "dos.example"),
        {"type_id": "no.Such.Type", "value": "tres"},
    ]
    r = add(env, batch)
    assert r.code == "unknown_type" and r.info.get("index") == 2
    assert env.summary()["entity_count"] == 0


def test_add_entities_idempotent_with_op_id(env):
    """F7-07: repetir con el mismo op_id no duplica ni sube la versión; con otro, se funde."""
    op = str(uuid.uuid4())
    first = add(env, [ent(env, "domain", "idem.example")], op_id=op).expect()
    v1 = env.summary()
    again = add(env, [ent(env, "domain", "idem.example")], op_id=op).expect()
    v2 = env.summary()
    assert again.sc["entities"][0]["id"] == first.sc["entities"][0]["id"]
    assert v2["entity_count"] == 1 and v2["version"] == v1["version"]
    other = add(env, [ent(env, "domain", "idem.example")], op_id=str(uuid.uuid4())).expect()
    assert other.sc["entities"][0]["merged"] is True
    assert env.summary()["entity_count"] == 1


@pytest.mark.parametrize("op_id", ["x", 5, "", NIL[:-1], "0" * 40])
def test_add_entities_bad_op_id(env, op_id):
    """F7-07: op_id debe ser UUID."""
    r = add(env, [ent(env, "domain", "op.example")], op_id=op_id)
    assert r.code == "invalid_input"


def test_add_entities_authored_as_agent_and_audited(env, admin):
    """F7-07/F7-14: la operación queda con autor agent:<usuario> y graph.ops como actor agente con el token."""
    add(env, [ent(env, "domain", "autor.example")]).expect()
    ops, _ = env.g().committed(0)
    assert any(env.owner.username in json.dumps(o) and "agent" in json.dumps(o) for o in ops), ops
    rows = [r for r in rows_for(admin, "graph.ops", actor_kind="agent", token_id=env.tok["id"])]
    assert rows and rows[0].get("actor_kind") == "agent"
    assert env.token not in json.dumps(rows)


def test_add_entities_concurrent_same_value_single_entity(env):
    """F7-07: 8 altas simultáneas del mismo valor dejan una sola entidad."""
    from concurrent.futures import ThreadPoolExecutor

    def go(_):
        return add(env, [ent(env, "domain", "carrera.example")]).ok

    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(go, range(8)))
    assert any(res)
    assert env.summary()["entity_count"] == 1


# ---------- add_link ----------
def test_add_link_across_graphs_not_found(env, make_env):
    """F7-07: un enlace con una entidad de otro grafo/caso da not_found y no crea nada."""
    other_env = make_env(env.owner)
    (mine,) = env.add(("domain", "mia.example"))
    (theirs,) = other_env.add(("domain", "suya.example"))
    for a, b in ((mine, theirs), (theirs, mine), (mine, NIL)):
        r = env.c("add_link", {"graph_id": env.gid, "source_id": a, "target_id": b})
        assert r.code == "not_found", r.http.text[:300]
    assert env.summary()["link_count"] == 0


@pytest.mark.parametrize("label", ["x" * 201, 5, ["a"], "a\x00b"])
def test_add_link_label_validation(env, label):
    """F7-06: etiqueta ≤ 200, texto sin NUL."""
    a, b = env.add(("domain", "l1.example"), ("domain", "l2.example"))
    r = env.c("add_link", {"graph_id": env.gid, "source_id": a, "target_id": b, "label": label})
    assert r.code == "invalid_input"


def test_add_link_duplicate_does_not_duplicate_and_op_id(env):
    """F7-07: mismo origen, destino y etiqueta suman recuento, no duplican; op_id idempotente."""
    a, b = env.add(("domain", "e1.example"), ("domain", "e2.example"))
    args = {"graph_id": env.gid, "source_id": a, "target_id": b, "label": "dup"}
    r1 = env.c("add_link", args).expect()
    r2 = env.c("add_link", args).expect()
    assert env.summary()["link_count"] == 1
    assert r1.sc["link_id"] == r2.sc["link_id"]
    op = str(uuid.uuid4())
    c = env.c("add_link", {**args, "label": "otra", "op_id": op}).expect()
    d = env.c("add_link", {**args, "label": "otra", "op_id": op}).expect()
    assert c.sc["link_id"] == d.sc["link_id"] and env.summary()["link_count"] == 2


# ---------- annotate ----------
def test_annotate_appends_never_replaces(env):
    """F7-07: la nota se añade con prefijo [agente] ; nunca sustituye la existente."""
    (eid,) = env.add(("domain", "nota.example"))
    for text in ("primera", "segunda"):
        env.c("annotate", {"graph_id": env.gid, "entity_id": eid, "note": text}).expect()
    note = (
        env.c("get_entity", {"graph_id": env.gid, "entity_id": eid})
        .expect()
        .sc["untrusted"]["note"]
    )
    assert "[agente] primera" in note and "[agente] segunda" in note
    assert note.index("primera") < note.index("segunda")


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"note": ""},
        {"note": "x" * 2001},
        {"bookmark": 5},
        {"bookmark": "no-existe-color"},
        {"note": 5},
    ],
)
def test_annotate_validation(env, args):
    """F7-06: al menos nota o bookmark válido; nota 1-2.000."""
    (eid,) = env.add(("domain", "val.example"))
    r = env.c("annotate", {"graph_id": env.gid, "entity_id": eid, **args})
    assert r.code == "invalid_input", r.http.text[:300]


def test_annotate_bookmark_set_and_clear_and_foreign_entity(env, make_env):
    """F7-07: bookmark se pone y se quita con null; una entidad de otro grafo es not_found."""
    (eid,) = env.add(("domain", "bm.example"))
    cat = env.owner.api.get("/api/catalog/entity-types")
    colors = None
    if cat.status_code == 200:
        colors = cat.json().get("bookmark_colors") or cat.json().get("bookmarks")
    color = (colors or ["red"])[0]
    color = color["id"] if isinstance(color, dict) else color
    r = env.c("annotate", {"graph_id": env.gid, "entity_id": eid, "bookmark": color})
    if r.ok:
        assert r.sc["bookmark"] == color
        assert (
            env.c("annotate", {"graph_id": env.gid, "entity_id": eid, "bookmark": None})
            .expect()
            .sc["bookmark"]
            is None
        )
    foreign = make_env(env.owner)
    (fe,) = foreign.add(("domain", "ajena.example"))
    assert (
        env.c("annotate", {"graph_id": env.gid, "entity_id": fe, "note": "x"}).code == "not_found"
    )


def test_annotate_note_too_long(env):
    """F7-06: la nota resultante no pasa de 100.000 caracteres (note_too_long)."""
    (eid,) = env.add(("domain", "grande.example"))
    tokens = [env.token, env.new_token(), env.new_token()]
    code = None
    for i in range(60):
        r = env.c(
            "annotate", {"graph_id": env.gid, "entity_id": eid, "note": "n" * 2000}, tokens[i // 18]
        )
        if r.is_error:
            code = r.code
            break
    assert code == "note_too_long", code


# ---------- export_graph ----------
@pytest.mark.parametrize("fmt", ["core.graphml", "core.rastro", "core.csv"])
def test_export_formats_hash_and_size(env, fmt):
    """F7-18: el fichero embebido coincide con su sha256/bytes y cabe en 1 MiB."""
    env.add(("domain", "exp1.example"), ("domain", "exp2.example"))
    r = env.c("export_graph", {"graph_id": env.gid, "format": fmt})
    if r.code == "unknown_format":
        pytest.skip(f"formato {fmt} no existe en este despliegue")
    r.expect()
    sc = r.sc
    res = next(c for c in r.content if c.get("type") == "resource")["resource"]
    raw = base64.b64decode(res["blob"]) if "blob" in res else res["text"].encode()
    assert sc["encoding"] == ("base64" if "blob" in res else "text")
    assert sc["bytes"] == len(raw) <= 1_048_576
    assert sc["sha256"] == hashlib.sha256(raw).hexdigest()
    assert res["uri"].startswith(f"rastro://graphs/{env.gid}/export/")
    assert sc["entities"] == 2


@pytest.mark.parametrize(
    "fmt", ["nope", "core.", "../etc/passwd", "", "core.graphml; rm -rf", None, 5]
)
def test_export_unknown_format(env, fmt):
    """F7-06: formato desconocido = unknown_format (o invalid_input por tipo), sin traza."""
    r = env.c("export_graph", {"graph_id": env.gid, "format": fmt})
    assert r.code in ("unknown_format", "invalid_input"), r.http.text[:300]
    assert "Traceback" not in r.http.text


def test_export_has_no_evidence_and_audited(env, admin):
    """F7-18: export auditado como graph.export de agente; la exportación no menciona evidencias."""
    env.add(("domain", "audit-exp.example"))
    r = env.c("export_graph", {"graph_id": env.gid, "format": "core.graphml"}).expect()
    assert "evidence" not in r.http.text.lower()
    rows = rows_for(admin, "graph.export", actor_kind="agent", token_id=env.tok["id"])
    assert rows


def test_export_too_large_reports_size(env):
    """F7-17: si el fichero pasa de 1 MiB, export_too_large con size; si cabe, ≤ 1 MiB."""
    pad = "p" * 1000
    for b in range(3):
        batch = [
            ent(env, "domain", f"big{b}-{i}.example", properties={f"k{j}": pad for j in range(5)})
            for i in range(300)
        ]
        up = add(env, batch, token=env.new_token())
        if not up.ok:
            pytest.skip(f"no se pudo preparar un grafo grande: {up.code}")
    r = env.c("export_graph", {"graph_id": env.gid, "format": "core.graphml"})
    if r.is_error:
        assert r.code == "export_too_large" and r.info["size"] > 1_048_576
        assert r.info.get("hint")
    else:
        assert r.sc["bytes"] <= 1_048_576
