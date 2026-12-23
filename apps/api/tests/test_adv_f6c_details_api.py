"""Pruebas adversariales a ciegas de `GET /api/catalog/entity-details` y `has_api_key` (F6c-04,
ADR 0018): acceso, paquete apagado, herencia sin duplicados, paquete instalable y clave."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from sqlalchemy import text

from rastro_api.core.catalog.service import load_catalog_service
from rastro_api.core.transforms.registry import load_registry
from rastro_api.db.base import get_engine
from rastro_api.main import app
from tests.conftest import Client, MakeClient
from tests.package_fixtures import upload, zip_of
from tests.transform_fixtures import DEMO, ROOT

URL = "/api/catalog/entity-details"
SECRET = "ADV-F6C-secret-key-12345"
CORE_DEP = [{"id": "core", "version": ">=1.0.0"}]

OTHER_TRANSFORM = """
from rastro_sdk import transform


@transform(id="other.y.thing", active=False, input="rastro.Domain", outputs=["rastro.Phrase"],
           version="1.0.0")
async def thing(entity, ctx):
    return []
"""


def prop(fid: str, *props: str, src: list[str] | None = None, **over: Any) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": fid,
        "label": f"Dato {fid}",
        "label_en": f"Fact {fid}",
        "property": list(props or ["country"]),
        "format": "text",
        "from": src if src is not None else ["demo.x.dns_to_ip"],
    }
    out.update(over)
    return out


def nprop(fid: str, **nb: Any) -> dict[str, Any]:
    out = prop(fid, src=[])
    del out["property"]
    out["neighbors"] = {"types": ["rastro.Phrase"], "show": "exists", **nb}
    return out


def entry(type_id: str, *facts: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_id, "facts": list(facts)}


def build(
    tmp_path: Path, demo_details: list[dict[str, Any]], other_details: list[dict[str, Any]] | None
) -> Any:
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    (plugins / "core").symlink_to(ROOT / "core")
    packages: dict[str, tuple[str, list[dict[str, Any]] | None, list[dict[str, str]]]] = {
        "demo": (DEMO, demo_details, CORE_DEP),
    }
    if other_details is not None:
        packages["other"] = (
            OTHER_TRANSFORM,
            other_details,
            [*CORE_DEP, {"id": "demo", "version": ">=1.0.0"}],
        )
    for pid, (src, details, deps) in packages.items():
        pkg = plugins / pid
        (pkg / "transforms").mkdir(parents=True)
        (pkg / "tests").mkdir()
        (pkg / "transforms" / "x.py").write_text(src, encoding="utf-8")
        manifest: dict[str, Any] = {
            "id": pid,
            "version": "1.0.0",
            "contract": 1,
            "name": pid,
            "author": "a",
            "license": "MIT",
            "depends": deps,
            "enabled_by_default": True,
            "transforms": ["transforms/x.py"],
        }
        if details is not None:
            manifest["entity_details"] = details
        (pkg / "package.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return load_registry(load_catalog_service(plugins), plugins)


@pytest.fixture
def install(tmp_path: Path) -> Iterator[Any]:
    old = app.state.transforms

    def apply(demo: list[dict[str, Any]], other: list[dict[str, Any]] | None = None) -> None:
        app.state.transforms = build(tmp_path, demo, other)

    yield apply
    app.state.transforms = old


@pytest.fixture(autouse=True)
async def clean_keys(started_app: None) -> None:
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM api_keys"))


async def details(client: Client) -> dict[str, list[dict[str, Any]]]:
    r = await client.get(URL)
    assert r.status_code == 200, r.text
    body: dict[str, list[dict[str, Any]]] = r.json()
    return body


def mine(facts: list[dict[str, Any]] | None, package: str = "demo") -> list[dict[str, Any]]:
    return [f for f in facts or [] if f["package"] == package]


# ---- acceso ----------------------------------------------------------------------------------


async def test_anonymous_is_rejected(anon: Client, install: Any) -> None:
    install([entry("rastro.IPv4Address", prop("a"))])
    assert (await anon.get(URL)).status_code == 401


@pytest.mark.parametrize("role", ["viewer", "analyst"])
async def test_any_role_can_read(make_user: MakeClient, install: Any, role: str) -> None:
    install([entry("rastro.IPv4Address", prop("a"))])
    c = await make_user(f"adv_{role}", role)
    body = await details(c)
    assert [f["id"] for f in mine(body["rastro.IPv4Address"])] == ["a"]


@pytest.mark.parametrize("method", ["post", "put", "delete", "patch"])
async def test_endpoint_is_read_only(admin: Client, install: Any, method: str) -> None:
    install([entry("rastro.IPv4Address", prop("a"))])
    r = await admin.request(method, URL, json={})
    assert r.status_code in (404, 405)


async def test_no_secret_or_server_paths_in_payload(admin: Client, install: Any) -> None:
    install([entry("rastro.IPv4Address", prop("a"))])
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    text_ = (await admin.get(URL)).text
    assert SECRET not in text_ and "/home/" not in text_ and "tmpdir" not in text_


# ---- forma y orden ---------------------------------------------------------------------------


async def test_payload_shape_and_property_kind(admin: Client, install: Any) -> None:
    nb = {"types": ["rastro.Phrase"], "labels": ["TXT"], "match": "^v=spf1", "show": "exists"}
    f2 = {**prop("spf"), "neighbors": nb}
    del f2["property"]
    install([entry("rastro.Domain", prop("p", "a", "b"), f2)])
    facts = mine((await details(admin))["rastro.Domain"])
    assert [f["id"] for f in facts] == ["p", "spf"]
    assert facts[0]["property"] == ["a", "b"] and "neighbors" not in facts[0]
    assert facts[1]["neighbors"] == nb and "property" not in facts[1]
    assert facts[1]["label"] == "Dato spf" and facts[1]["label_en"] == "Fact spf"
    assert facts[1]["format"] == "text" and facts[1]["from"] == ["demo.x.dns_to_ip"]


async def test_order_within_type_follows_manifest(admin: Client, install: Any) -> None:
    ids = ["z", "a", "m", "b"]
    install([entry("rastro.Domain", *[prop(i) for i in ids])])
    got = [f["id"] for f in mine((await details(admin))["rastro.Domain"])]
    assert got == ids


async def test_only_types_with_facts_appear(admin: Client, install: Any) -> None:
    install([entry("rastro.Domain", prop("a"))])
    body = await details(admin)
    assert "rastro.Domain" in body and all(v for v in body.values())
    assert "rastro.Port" not in body or mine(body["rastro.Port"]) == []


# ---- herencia --------------------------------------------------------------------------------


async def test_descendant_inherits_ancestors_own_first(admin: Client, install: Any) -> None:
    install(
        [
            entry("rastro.Organization", prop("org_a"), prop("org_b")),
            entry("rastro.Company", prop("co_a")),
        ]
    )
    body = await details(admin)
    assert [f["id"] for f in mine(body["rastro.Company"])] == ["co_a", "org_a", "org_b"]
    assert [f["id"] for f in mine(body["rastro.Organization"])] == ["org_a", "org_b"]


async def test_inheritance_does_not_duplicate_same_package_id(admin: Client, install: Any) -> None:
    install(
        [
            entry("rastro.Organization", prop("shared", "p_org"), prop("only_org")),
            entry("rastro.Company", prop("shared", "p_co")),
        ]
    )
    facts = mine((await details(admin))["rastro.Company"])
    ids = [f["id"] for f in facts]
    assert ids.count("shared") == 1 and sorted(ids) == ["only_org", "shared"]
    keys = [(f["package"], f["id"]) for f in (await details(admin))["rastro.Company"]]
    assert len(keys) == len(set(keys))


async def test_same_id_in_two_packages_is_not_a_duplicate(admin: Client, install: Any) -> None:
    install(
        [entry("rastro.Domain", prop("dup"))],
        [entry("rastro.Domain", prop("dup", src=["other.y.thing"]))],
    )
    facts = (await details(admin))["rastro.Domain"]
    pairs = [(f["package"], f["id"]) for f in facts if f["id"] == "dup"]
    assert sorted(pairs) == [("demo", "dup"), ("other", "dup")]


async def test_no_cross_type_leak_to_siblings(admin: Client, install: Any) -> None:
    install([entry("rastro.Company", prop("co_only")), entry("rastro.Domain", prop("dom_only"))])
    body = await details(admin)
    assert "co_only" not in [f["id"] for f in body.get("rastro.Domain", [])]
    assert "dom_only" not in [f["id"] for f in body.get("rastro.Company", [])]
    assert "co_only" not in [f["id"] for f in body.get("rastro.Organization", [])]


# ---- apagar paquetes y transforms -------------------------------------------------------------


async def test_disabled_package_loses_its_facts(admin: Client, install: Any) -> None:
    install([entry("rastro.Domain", prop("a"))])
    assert mine((await details(admin))["rastro.Domain"])
    r = await admin.put("/api/admin/packages/demo", json={"enabled": False})
    assert r.status_code == 200, r.text
    body = await details(admin)
    assert mine(body.get("rastro.Domain")) == []
    assert "demo" not in {f["package"] for fs in body.values() for f in fs}
    assert "demo.x." not in (await admin.get(URL)).text
    await admin.put("/api/admin/packages/demo", json={"enabled": True})
    assert mine((await details(admin))["rastro.Domain"])


async def test_disabled_package_vanishes_from_other_packages_from(
    admin: Client, install: Any
) -> None:
    install(
        [entry("rastro.Domain", prop("d"))],
        [entry("rastro.Domain", prop("o", src=["other.y.thing", "demo.x.dns_to_ip"]))],
    )
    got = mine((await details(admin))["rastro.Domain"], "other")[0]
    assert got["from"] == ["other.y.thing", "demo.x.dns_to_ip"]
    await admin.put("/api/admin/packages/demo", json={"enabled": False})
    got = mine((await details(admin))["rastro.Domain"], "other")[0]
    assert got["from"] == ["other.y.thing"]
    assert "demo." not in str(got)


async def test_disabled_transform_vanishes_from_from(admin: Client, install: Any) -> None:
    install([entry("rastro.Domain", prop("a", src=["demo.x.dns_to_ip", "demo.x.any"]))])
    r = await admin.put("/api/admin/transforms/demo.x.any", json={"enabled": False})
    assert r.status_code == 200, r.text
    fact = mine((await details(admin))["rastro.Domain"])[0]
    assert fact["from"] == ["demo.x.dns_to_ip"]


async def test_all_from_disabled_leaves_fact_with_empty_from(admin: Client, install: Any) -> None:
    install([entry("rastro.Domain", prop("a", src=["demo.x.any"]))])
    await admin.put("/api/admin/transforms/demo.x.any", json={"enabled": False})
    fact = mine((await details(admin))["rastro.Domain"])
    assert len(fact) == 1 and fact[0]["from"] == []


async def test_dependency_off_hides_dependents_from(admin: Client, install: Any) -> None:
    """Un hecho de `other` con `from` en `demo`: al apagar `other`, no queda nada de `other`."""
    install(
        [entry("rastro.Domain", prop("d"))],
        [entry("rastro.Domain", prop("o", src=["demo.x.dns_to_ip"]))],
    )
    await admin.put("/api/admin/packages/other", json={"enabled": False})
    facts = (await details(admin))["rastro.Domain"]
    assert mine(facts, "other") == [] and mine(facts)


async def test_non_admin_cannot_toggle_and_listing_unchanged(
    make_user: MakeClient, install: Any
) -> None:
    install([entry("rastro.Domain", prop("a"))])
    c = await make_user("adv_viewer2", "viewer")
    assert (await c.put("/api/admin/packages/demo", json={"enabled": False})).status_code == 403
    assert mine((await details(c))["rastro.Domain"])


# ---- el paquete no arranca con un manifiesto malo --------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        [entry("rastro.Nope", prop("a"))],
        [entry("rastro.Domain", nprop("a", match="(a+)+"))],
        [entry("rastro.Domain", nprop("a", match="(?=a)b"))],
        [entry("rastro.Domain", nprop("a", match="(a)\\1"))],
        [entry("rastro.Domain", nprop("a", types=["rastro.Nope"]))],
    ],
)
def test_registry_refuses_bad_types_and_match(tmp_path: Path, bad: list[dict[str, Any]]) -> None:
    """ADR 0018: la API vuelve a comprobar los tipos y `match` al cargar y no arranca si fallan."""
    with pytest.raises(Exception):  # noqa: B017 - no se conoce la clase del error
        build(tmp_path, bad, None)


# ---- paquete instalable -----------------------------------------------------------------------

INSTALL_DETAILS = [entry("rastro.Phrase", prop("a", src=[]))]


@pytest.mark.parametrize(
    "extra",
    [
        INSTALL_DETAILS,
        [entry("acme.Widget", prop("w", "serial", src=[]))],
        [entry("rastro.Phrase", nprop("m", match="^a"))],
    ],
)
async def test_installable_package_with_entity_details_is_422(admin: Client, extra: Any) -> None:
    r = await upload(admin, zip_of("acme", entity_details=extra))
    assert r.status_code == 422, r.text
    assert "package_invalid" in r.text
    listed = (await admin.get("/api/admin/packages")).json()["packages"]
    assert "acme" not in {p["id"] for p in listed}
    assert "acme" not in {f["package"] for fs in (await details(admin)).values() for f in fs}


async def test_installable_empty_entity_details_does_not_crash(admin: Client) -> None:
    r = await upload(admin, zip_of("acme", entity_details=[]))
    assert r.status_code in (201, 422), r.text


# ---- has_api_key -----------------------------------------------------------------------------


async def transforms_by_id(c: httpx.AsyncClient) -> dict[str, dict[str, Any]]:
    r = await c.get("/api/transforms")
    assert r.status_code == 200, r.text
    return {t["id"]: t for t in r.json()}


async def test_has_api_key_false_without_key(admin: Client, install: Any) -> None:
    install([])
    t = await transforms_by_id(admin)
    assert t["demo.x.keyed"]["has_api_key"] is False
    assert t["demo.x.optkey"]["has_api_key"] is False


async def test_has_api_key_false_for_transforms_without_key(admin: Client, install: Any) -> None:
    install([])
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    t = await transforms_by_id(admin)
    for tid in ("demo.x.dns_to_ip", "demo.x.any", "demo.x.personal", "demo.x.slow"):
        assert t[tid]["has_api_key"] is False, tid


async def test_has_api_key_with_org_key(admin: Client, make_user: MakeClient, install: Any) -> None:
    install([])
    other = await make_user("adv_org_user", "analyst")
    r = await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    assert r.status_code == 200, r.text
    for c in (admin, other):
        t = await transforms_by_id(c)
        assert t["demo.x.keyed"]["has_api_key"] is True
        assert t["demo.x.optkey"]["has_api_key"] is True
    assert SECRET not in (await other.get("/api/transforms")).text


async def test_has_api_key_with_own_key_is_per_user(
    admin: Client, make_user: MakeClient, install: Any
) -> None:
    install([])
    a = await make_user("adv_key_a", "analyst")
    b = await make_user("adv_key_b", "viewer")
    r = await a.put("/api/me/api-keys", json={"source_id": "demokey", "secret": SECRET})
    assert r.status_code == 200, r.text
    assert (await transforms_by_id(a))["demo.x.keyed"]["has_api_key"] is True
    assert (await transforms_by_id(b))["demo.x.keyed"]["has_api_key"] is False
    assert (await transforms_by_id(admin))["demo.x.keyed"]["has_api_key"] is False
    assert (await a.delete("/api/me/api-keys/demokey")).status_code == 204
    assert (await transforms_by_id(a))["demo.x.keyed"]["has_api_key"] is False


async def test_has_api_key_drops_when_org_key_deleted(admin: Client, install: Any) -> None:
    install([])
    await admin.put("/api/admin/api-keys", json={"source_id": "demokey", "secret": SECRET})
    assert (await transforms_by_id(admin))["demo.x.keyed"]["has_api_key"] is True
    assert (await admin.delete("/api/admin/api-keys/demokey")).status_code == 204
    assert (await transforms_by_id(admin))["demo.x.keyed"]["has_api_key"] is False


async def test_transforms_listing_requires_login(anon: Client, install: Any) -> None:
    install([])
    assert (await anon.get("/api/transforms")).status_code == 401
