"""Machines de los paquetes instalables (F5-01, F5-02; docs/api/F5.md §1): se validan al instalar
contra el catálogo y los transforms, y aparecen y desaparecen con el paquete."""

from typing import Any

import yaml

from rastro_sdk.package_archive import pack
from tests.conftest import AuditReader, Client
from tests.package_fixtures import files, upload


def machine(pkg: str = "acme", name: str = "huella", **over: Any) -> bytes:
    doc: dict[str, Any] = {
        "id": f"{pkg}.{name}",
        "display_name": "Huella de Acme",
        "input": "rastro.Domain",
        "steps": [{"run": "core.dns.domain_to_ipv4"}, {"bookmark": "green"}],
    }
    doc.update(over)
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False).encode()


def zip_with(machines: dict[str, bytes], pkg: str = "acme") -> bytes:
    return pack({**files(pkg), **machines})


async def test_installed_machine_is_listed_and_goes_away_on_uninstall(admin: Client) -> None:
    r = await upload(admin, zip_with({"machines/huella.yaml": machine()}))
    assert r.status_code == 201, r.text
    got = await admin.get("/api/machines/acme.huella")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["source"] == "package" and body["package"] == "acme"
    assert body["available"] is True and body["editable"] is False
    assert "acme.huella" in [m["ref"] for m in (await admin.get("/api/machines")).json()]
    assert (await admin.delete("/api/admin/packages/acme")).status_code == 200
    assert (await admin.get("/api/machines/acme.huella")).status_code == 404


async def test_machine_with_unknown_transform_rejects_the_whole_package(
    admin: Client, audit_log: AuditReader
) -> None:
    bad = machine(name="mala", steps=[{"run": "core.nope.nada"}])
    r = await upload(admin, zip_with({"machines/buena.yaml": machine(), "machines/mala.yaml": bad}))
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["detail"] == "package_machine_invalid"
    assert list(body["problems"]) == ["machines/mala.yaml"]
    [problem] = body["problems"]["machines/mala.yaml"]
    assert problem["code"] == "unknown_transform" and problem["line"] >= 1
    packages = (await admin.get("/api/admin/packages")).json()["packages"]
    assert "acme" not in [p["id"] for p in packages]
    assert (await admin.get("/api/machines/acme.huella")).status_code == 404


async def test_machine_that_does_not_load_gives_problems_per_file(admin: Client) -> None:
    r = await upload(admin, zip_with({"machines/rota.yaml": b"display_name: x\nsteps: 3\n"}))
    assert r.status_code == 422
    body = r.json()
    assert body["detail"] == "package_machine_invalid"
    codes = {p["code"] for p in body["problems"]["machines/rota.yaml"]}
    assert "missing_key" in codes


async def test_machine_using_a_type_of_the_same_package_validates(admin: Client) -> None:
    own = machine(input="acme.Widget", steps=[{"filter": {"type": "acme.Widget"}}])
    r = await upload(admin, zip_with({"machines/propia.yaml": own}))
    assert r.status_code == 201, r.text
    assert (await admin.get("/api/machines/acme.huella")).json()["inputs"] == ["acme.Widget"]


async def test_disabled_transform_installs_but_machine_is_unavailable(admin: Client) -> None:
    r = await admin.put("/api/admin/transforms/core.dns.domain_to_ipv4", json={"enabled": False})
    assert r.status_code == 200
    r = await upload(admin, zip_with({"machines/huella.yaml": machine()}))
    assert r.status_code == 201, r.text
    body = (await admin.get("/api/machines/acme.huella")).json()
    assert body["available"] is False
    assert body["unavailable"] == [
        {"transform": "core.dns.domain_to_ipv4", "code": "disabled_transform"}
    ]


async def test_custom_is_a_reserved_package_id(admin: Client) -> None:
    r = await upload(admin, pack(files("custom")))
    assert (r.status_code, r.json()["detail"]) == (409, "package_id_reserved")
