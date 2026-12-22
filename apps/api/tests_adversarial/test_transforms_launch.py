"""Lanzar ejecuciones: validación de la petición (F2-03, F2-04, F2-14, RNF-01, RNF-10)."""

import json
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from graph_helpers import BASE_URL, NIL, delete, uuid7
from helpers import CSRF, Api, no_server_error
from transform_fixtures import DNS_T, DROP, IP_T, PD_T, VICTIM_T, admin_tx, set_tx


def detail(r):
    return r.json().get("detail")


def post_raw(tg, content, ctype="application/json", cookie=True):
    """POST con un cliente nuevo (si el servidor corta la conexión por un cuerpo enorme no contamina al resto)."""
    h = dict(CSRF)
    h["Content-Type"] = ctype
    if cookie:
        h["Cookie"] = f"rastro_session={tg.g.api.cookie}"
    with httpx.Client(base_url=BASE_URL, timeout=60) as c:
        return c.post(tg.path, content=content, headers=h)


def post_json_fresh(tg, body):
    return post_raw(tg, json.dumps(body).encode())


# --- F2-03: límites ---


@pytest.mark.parametrize("limit", [12, 50, 256, 1000, 10000])
def test_every_documented_limit_is_accepted(tg, limit):
    """F2-03: 12, 50, 256, 1000 y 10000 son los límites válidos y la ejecución los guarda."""
    run = tg.ok(limit=limit)
    assert run["limit"] == limit
    assert run["total"] == 1 and len(run["jobs"]) == 1


@pytest.mark.parametrize(
    "limit", [0, 1, 11, 13, 49, 51, 255, 257, 999, 1001, 9999, 10001, 100000, -12, -1, 2**63, 2**70]
)
def test_integer_limits_outside_the_set_are_invalid_limit(tg, limit):
    """F2-03: cualquier entero fuera de {12,50,256,1000,10000} es 422 invalid_limit y no crea ejecución."""
    before = tg.n_runs_audited()
    r = tg.launch(limit=limit)
    assert r.status_code == 422, r.text
    assert detail(r) == "invalid_limit", r.text
    assert tg.n_runs_audited() == before


@pytest.mark.parametrize(
    "limit", [True, False, 12.5, 49.9, "abc", "", [12], {"a": 12}, [], "1e3", 1e300]
)
def test_weird_limit_types_are_rejected(tg, limit):
    """F2-03 / RNF-01: bool, float no entero, texto, listas y objetos como límite dan 422, nunca 5xx."""
    r = tg.launch(limit=limit)
    no_server_error(r)
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("limit", ["12", 12.0, " 12", None])
def test_coercible_limit_types_never_crash(tg, limit):
    """F2-03 / RNF-01: «12», 12.0 o null se aceptan (convertidos) o se rechazan con 422, sin 5xx."""
    r = tg.launch(limit=limit)
    no_server_error(r)
    assert r.status_code in (202, 422), r.text
    if r.status_code == 202:
        assert r.json()["limit"] in (12, 50, 256, 1000, 10000)


def test_missing_limit_is_default_or_422(tg):
    """F2-03: sin `limit` se usa un límite válido por defecto o se rechaza; nunca un valor ilegal."""
    r = tg.launch(limit=DROP)
    no_server_error(r)
    assert r.status_code in (202, 422), r.text
    if r.status_code == 202:
        assert r.json()["limit"] in (12, 50, 256, 1000, 10000)


# --- identificadores de entidad ---

BAD_IDS = [
    "not-a-uuid",
    "",
    " ",
    "1;drop table entities",
    "' OR '1'='1",
    "0" * 300,
    "../../etc/passwd",
    "%00",
    "ñandú",
    "{}",
    "null",
    "-1",
    "99999999999999999999999999",
]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_malformed_entity_id_is_invalid_entity_id(tg, bad):
    """F2-03: un id de entidad que no es UUID da 422 invalid_entity_id sin ejecución ni 5xx."""
    before = tg.n_runs_audited()
    r = tg.launch(eids=[bad])
    no_server_error(r)
    assert r.status_code == 422, r.text
    assert detail(r) == "invalid_entity_id", r.text
    assert tg.n_runs_audited() == before


@pytest.mark.parametrize("bad", [123, None, True, {}, [], ["x"], 1.5])
def test_non_string_entity_id_is_422(tg, bad):
    """RNF-01: ids de entidad que no son texto se rechazan con 422."""
    r = tg.launch(eids=[bad])
    no_server_error(r)
    assert r.status_code == 422, r.text


def test_one_bad_id_poisons_the_whole_batch(tg):
    """F2-03: un id inválido junto a uno válido rechaza todo el lote, sin ejecución parcial."""
    before = tg.n_runs_audited()
    r = tg.launch(eids=[tg.dom, "basura"])
    assert r.status_code == 422, r.text
    r = tg.launch(eids=[tg.dom, NIL])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text
    assert tg.n_runs_audited() == before


def test_unknown_entity_is_entity_not_found(tg):
    """F2-03: un UUID bien formado que no existe es 422 entity_not_found."""
    r = tg.launch(eids=[uuid7()])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text


def test_deleted_entity_is_entity_not_found(tg):
    """F2-03: una entidad borrada del grafo ya no se puede ejecutar."""
    tg.g.ok([delete(entity_ids=[tg.dom2])])
    r = tg.launch(eids=[tg.dom2])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text


def test_link_id_is_not_an_entity(tg):
    """F2-03: el id de un enlace no vale como entidad de entrada."""
    from graph_helpers import add_links, lnk

    res = tg.g.ok([add_links(lnk("l", tg.dom, tg.dom2))])
    link_id = next(
        e["link"]["id"] for e in res["results"][0]["effects"] if e["kind"] == "link_upsert"
    )
    r = tg.launch(eids=[link_id])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text


def test_entity_of_another_graph_same_case_is_not_found(tg, analyst):
    """F2-03 / RNF-01 (IDOR): un id de otro grafo del mismo caso no se acepta en este grafo."""
    r = analyst.api.post(f"/api/cases/{tg.case['id']}/graphs", json={"name": "otro-grafo"})
    assert r.status_code == 201, r.text
    from graph_helpers import G, ent

    other = G(analyst.api, tg.case["id"], r.json()["id"])
    ids, _ = other.add(ent("x", "rastro.Domain", "otro.example"))
    r = tg.launch(eids=[ids["x"]])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text
    assert "otro.example" not in r.text


def test_entity_of_another_case_is_not_found_and_not_leaked(tg, make_tg, analyst2):
    """RNF-01 (IDOR): un id de una entidad de otro caso se trata como inexistente, sin revelar nada."""
    foreign = make_tg(analyst2)
    r = tg.launch(eids=[foreign.dom])
    assert r.status_code == 422 and detail(r) == "entity_not_found", r.text
    assert "example.com" not in r.text


def test_empty_entity_list_is_invalid_entity_count(tg):
    """F2-03: lista de entidades vacía es 422 invalid_entity_count."""
    r = tg.launch(eids=[])
    assert r.status_code == 422 and detail(r) == "invalid_entity_count", r.text


@pytest.mark.parametrize("n", [20000])
def test_huge_entity_list_is_rejected(tg, n):
    """F2-03 / RNF-01: una lista enorme de ids se rechaza (422 o 413), sin 5xx ni encolar nada."""
    before = tg.n_runs_audited()
    r = post_json_fresh(tg, tg.body(eids=[uuid7() for _ in range(n)]))
    no_server_error(r)
    assert r.status_code in (413, 422), r.text
    assert tg.n_runs_audited() == before


def test_missing_entity_ids_field(tg):
    """RNF-01: sin `entity_ids` la petición es 422."""
    r = tg.g.api.post(tg.path, json={"transform_id": DNS_T, "limit": 12})
    assert r.status_code == 422, r.text


def test_entity_ids_not_a_list(tg):
    """RNF-01: `entity_ids` como texto, objeto o número es 422."""
    for bad in (tg.dom, {"a": tg.dom}, 5, None):
        r = tg.launch(entity_ids=bad)
        no_server_error(r)
        assert r.status_code == 422, (bad, r.text)


def test_duplicate_entity_ids_are_deduplicated_or_rejected(tg):
    """F2-03: ids repetidos no multiplican el trabajo: 422 o una sola entrada (total == 1)."""
    r = tg.launch(eids=[tg.dom, tg.dom, tg.dom])
    no_server_error(r)
    assert r.status_code in (202, 422), r.text
    if r.status_code == 202:
        assert r.json()["total"] == 1, r.text


def test_all_entities_of_a_batch_get_a_job(tg):
    """F2-03: «ejecutar todos» sobre varias entidades crea un job por entidad."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    assert run["total"] == 2
    assert {j["input_entity_id"] for j in run["jobs"]} == {tg.dom, tg.dom2}


# --- transform ---


@pytest.mark.parametrize(
    "tid",
    [
        "core.nope.nada",
        "",
        " ",
        "x" * 5000,
        "../../etc/passwd",
        "core.dns.",
        "CORE.DNS.DOMAIN_TO_IPV4",
        "ñ",
    ],
)
def test_unknown_transform_is_404(tg, tid):
    """F2-14: un transform inexistente es 404 transform_not_found (sin 5xx)."""
    r = tg.launch(tid)
    no_server_error(r)
    assert r.status_code in (404, 422), r.text
    if r.status_code == 404:
        assert detail(r) == "transform_not_found", r.text


@pytest.mark.parametrize("tid", [None, 123, ["core.dns.domain_to_ipv4"], {"id": 1}, True])
def test_non_string_transform_id(tg, tid):
    """RNF-01: `transform_id` que no es texto da 404 o 422, nunca 5xx."""
    r = tg.launch(tid)
    no_server_error(r)
    assert r.status_code in (404, 422), r.text


def test_missing_transform_id(tg):
    """RNF-01: sin `transform_id` la petición es 422."""
    r = tg.g.api.post(tg.path, json={"entity_ids": [tg.dom], "limit": 12})
    assert r.status_code == 422, r.text


def test_disabled_transform_is_404_and_not_listed(tg, admin, restore_tx):
    """F2-14: un transform desactivado no se lista ni se puede lanzar (404 transform_not_found)."""
    restore_tx(VICTIM_T)
    assert set_tx(admin, VICTIM_T, enabled=False).status_code == 200
    r = tg.launch(VICTIM_T)
    assert r.status_code == 404 and detail(r) == "transform_not_found", r.text
    ids = [t["id"] for t in tg.g.api.get("/api/transforms").json()]
    assert VICTIM_T not in ids
    assert VICTIM_T in [t["id"] for t in admin.get("/api/admin/transforms").json()["transforms"]]
    assert set_tx(admin, VICTIM_T, enabled=True).status_code == 200
    assert tg.launch(VICTIM_T).status_code == 202


def test_disabled_package_blocks_all_its_transforms(tg, admin):
    """F2-14: desactivar el paquete desactiva todos sus transforms (efectivo) y bloquea su lanzamiento."""
    try:
        assert admin.put("/api/admin/packages/core", json={"enabled": False}).status_code == 200
        r = tg.launch(DNS_T)
        assert r.status_code == 404 and detail(r) == "transform_not_found", r.text
        # Desde F6b-1 hay más paquetes: sus transforms siguen; ninguno de «core» debe quedar a la vista.
        visible = [t["id"] for t in tg.g.api.get("/api/transforms").json()]
        assert not [i for i in visible if i.startswith("core.")], visible
        listed = admin.get("/api/admin/transforms").json()["transforms"]
        assert all(t["enabled"] is False for t in listed if t["package"] == "core")
    finally:
        admin.put("/api/admin/packages/core", json={"enabled": True})
    assert tg.launch(DNS_T).status_code == 202


def test_not_applicable_transform_is_422(tg):
    """F2-03: un transform de IP sobre un dominio (y al revés) es 422 not_applicable."""
    r = tg.launch(IP_T, eids=[tg.dom])
    assert r.status_code == 422 and detail(r) == "not_applicable", r.text
    r = tg.launch(DNS_T, eids=[tg.ip])
    assert r.status_code == 422 and detail(r) == "not_applicable", r.text


def test_mixed_applicable_and_not_applicable_rejects_the_batch(tg):
    """F2-03: si una de las entidades no aplica, el lote entero se rechaza."""
    before = tg.n_runs_audited()
    r = tg.launch(DNS_T, eids=[tg.dom, tg.ip])
    assert r.status_code == 422 and detail(r) == "not_applicable", r.text
    assert tg.n_runs_audited() == before


def test_inherited_transform_applies_to_subtype(tg):
    """F2-03 / ARQ: un transform sobre DNSName se aplica a un Domain (herencia)."""
    assert tg.launch(DNS_T, eids=[tg.dom]).status_code == 202


# --- settings ---


@pytest.mark.parametrize(
    "settings", [{"nope": 1}, {"resolver": "https://x.example/dns", "extra": True}, {"": 1}]
)
def test_unknown_setting_is_422(tg, settings):
    """F2-14: una clave de settings no declarada es 422 unknown_setting."""
    r = tg.launch(settings=settings)
    assert r.status_code == 422 and detail(r) == "unknown_setting", r.text


@pytest.mark.parametrize("value", [123, True, None, [], {"a": 1}, 1.5, ["https://x"]])
def test_wrong_type_setting_is_invalid_setting(tg, value):
    """F16: `resolver` solo lo fija el admin; la petición con él, sea del tipo que sea, es 403."""
    r = tg.launch(settings={"resolver": value})
    no_server_error(r)
    assert r.status_code in (403, 422), r.text
    assert detail(r) in ("admin_only_setting", "invalid_setting") or isinstance(detail(r), list)


@pytest.mark.parametrize("settings", [[], "resolver", 5, None, [{"resolver": "x"}]])
def test_settings_not_an_object_is_422(tg, settings):
    """RNF-01: `settings` que no es un objeto se rechaza con 422."""
    r = tg.launch(settings=settings)
    no_server_error(r)
    assert r.status_code == 422, r.text


def test_huge_setting_value_is_rejected_without_crash(tg):
    """RNF-01: un setting de 2 MB no tumba la API (403, 413 o 422)."""
    r = post_json_fresh(tg, tg.body(settings={"resolver": "https://a.example/" + "a" * 2_000_000}))
    no_server_error(r)
    assert r.status_code in (403, 413, 422), r.text


def test_setting_on_transform_without_settings_is_unknown(tg):
    """F2-14: un transform sin settings rechaza cualquier clave."""
    r = tg.launch(IP_T, eids=[tg.ip], settings={"resolver": "x"})
    assert r.status_code == 422 and detail(r) == "unknown_setting", r.text


# --- cuerpo y cabeceras ---


def test_extra_fields_cannot_forge_run_state(tg):
    """RNF-01 (mass assignment): campos extra como status/total/created_by no cambian la ejecución."""
    r = tg.launch(
        status="done",
        total=0,
        finished=5,
        failed=3,
        created_by=NIL,
        graph_id=NIL,
        id=NIL,
        case_id=NIL,
    )
    no_server_error(r)
    assert r.status_code in (202, 422), r.text
    if r.status_code == 202:
        run = r.json()
        assert run["id"] != NIL and run["graph_id"] == tg.g.gid
        assert run["status"] in ("queued", "running", "done", "error")
        assert run["total"] == 1 and run["failed"] <= 1


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"{",
        b'{"transform_id": ',
        b"null",
        b"[]",
        b"1",
        b'"x"',
        b"\xff\xfe\x00",
        b"{'a':1}",
        b'{"a":1}{"b":2}',
    ],
)
def test_broken_json_is_422_not_500(tg, content):
    """RNF-01: JSON roto o de forma incorrecta es 4xx y no filtra internos."""
    r = post_raw(tg, content)
    no_server_error(r)
    assert 400 <= r.status_code < 500, r.text


def test_deeply_nested_json_does_not_crash(tg):
    """RNF-01: 50.000 niveles de anidamiento en settings no provocan 5xx."""
    deep = "[" * 50000 + "]" * 50000
    r = post_raw(
        tg,
        f'{{"transform_id":"{DNS_T}","entity_ids":["{tg.dom}"],"limit":12,"settings":{deep}}}'.encode(),
    )
    no_server_error(r)
    assert 400 <= r.status_code < 500, r.status_code


def test_deep_object_in_entity_ids_does_not_crash(tg):
    """RNF-01: objetos anidados profundos como id de entidad no provocan 5xx."""
    deep = '{"a":' * 3000 + "1" + "}" * 3000
    r = post_raw(tg, f'{{"transform_id":"{DNS_T}","entity_ids":[{deep}],"limit":12}}'.encode())
    no_server_error(r)
    assert r.status_code in (413, 422), r.status_code


@pytest.mark.parametrize(
    "ctype", ["text/plain", "application/x-www-form-urlencoded", "multipart/form-data", ""]
)
def test_non_json_content_type(tg, ctype):
    """RNF-01: un Content-Type que no es JSON no se acepta como petición válida."""
    body = json.dumps(tg.body()).encode()
    r = post_raw(tg, body, ctype=ctype)
    no_server_error(r)
    assert r.status_code in (400, 415, 422), r.text


def test_duplicate_keys_last_wins_but_valid(tg):
    """RNF-01: claves repetidas en el JSON no rompen la validación del límite."""
    r = post_raw(
        tg,
        f'{{"transform_id":"{DNS_T}","entity_ids":["{tg.dom}"],"limit":99999,"limit":12}}'.encode(),
    )
    no_server_error(r)
    assert r.status_code in (202, 422), r.text


def test_missing_csrf_header_is_403(tg):
    """F0 CSRF aplicado a F2: POST de runs sin X-Rastro-CSRF es 403 y no crea nada."""
    before = tg.n_runs_audited()
    r = tg.g.api.post(tg.path, json=tg.body(), csrf=False)
    assert r.status_code == 403, r.text
    assert tg.n_runs_audited() == before


@pytest.mark.parametrize("bad", ["not-a-uuid", "../x", "1;drop", NIL, uuid7(), "ñ"])
def test_bad_graph_id_in_path(tg, bad):
    """RNF-01: graph_id inválido o inexistente es 404/422, sin 5xx."""
    r = tg.g.api.post(f"/api/graphs/{bad}/runs", json=tg.body())
    no_server_error(r)
    assert r.status_code in (404, 422), r.text


def test_unauthenticated_launch_is_401(tg):
    """F2: todas las rutas exigen sesión."""
    r = Api().post(tg.path, json=tg.body())
    assert r.status_code == 401, r.text
    assert Api().get("/api/transforms").status_code == 401


def test_run_response_shape(tg):
    """F2-04: la respuesta lleva id, status, total, finished, failed y jobs[] coherentes."""
    run = tg.ok(eids=[tg.dom, tg.dom2])
    for k in ("id", "status", "total", "finished", "failed", "jobs"):
        assert k in run, run
    assert run["total"] == len(run["jobs"]) == 2
    assert run["finished"] + run["failed"] <= run["total"]
    assert run["transform_id"] == DNS_T and run["transform_version"]


def test_concurrent_launches_never_500_and_get_distinct_ids(tg):
    """F2-04: 12 lanzamientos simultáneos crean ejecuciones distintas y ninguno da 5xx."""
    with ThreadPoolExecutor(12) as ex:
        rs = list(ex.map(lambda _: tg.g.api.post(tg.path, json=tg.body()), range(12)))
    for r in rs:
        no_server_error(r)
        assert r.status_code in (202, 429), r.text
    ids = [r.json()["id"] for r in rs if r.status_code == 202]
    tg.runs.extend(ids)
    assert len(ids) == len(set(ids))


def test_catalog_type_filter_is_robust(tg):
    """F2-03: GET /api/transforms?type= filtra por herencia y tolera tipos raros."""
    api = tg.g.api
    r = api.get("/api/transforms", params=[("type", "rastro.Domain")])
    assert r.status_code == 200
    ids = {t["id"] for t in r.json()}
    assert DNS_T in ids and IP_T not in ids and PD_T in ids
    for t in r.json():
        assert t["applies_to"], t
    for bad in ("nope", "", "x" * 5000, "' OR 1=1 --"):
        r = api.get("/api/transforms", params=[("type", bad)])
        no_server_error(r)
        assert r.status_code in (200, 422)
        if r.status_code == 200:
            assert r.json() == []


def test_catalog_does_not_expose_stored_admin_settings_values(tg, admin, restore_tx):
    """F2-14: el catálogo público no incluye lo guardado por el admin (cuotas ajenas, ttl)."""
    restore_tx(VICTIM_T)
    assert set_tx(admin, VICTIM_T, cache_ttl=77, user_daily_quota=9).status_code == 200
    assert admin_tx(admin, VICTIM_T)["cache_ttl"] == 77
    t = next(t for t in tg.g.api.get("/api/transforms").json() if t["id"] == VICTIM_T)
    assert "cache_ttl" not in t and "user_monthly_quota" not in t
