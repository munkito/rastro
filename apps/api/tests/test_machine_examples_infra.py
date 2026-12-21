"""«Pivotado de IP», «Inventario de nombres en certificados» y «Superficie expuesta» con el
stub de fuentes (F5 · E9b). Valores de documentación (RFC 5737) y dominios `*.example`."""

from typing import Any

from tests.conftest import Client
from tests.machine_examples_fixtures import (
    ctx,
    entities,
    fresh_cache,
    graph_with,
    run_machine,
    stub_url,
)

__all__ = ["ctx", "fresh_cache", "stub_url"]
pytest_plugins = ["tests.machine_run_fixtures"]
DOMAIN = "empresa.example"
PORTS = {"22", "80", "443", "3389"}


async def marks(client: Client, gid: str, type_id: str) -> dict[str, str | None]:
    return {v: e["bookmark"] for v, e in (await entities(client, gid, type_id)).items()}


async def test_ip_pivot(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.IPv4Address", "203.0.113.10")
    run = await run_machine(admin, ctx, "core.ip_pivot", gid, ids)
    assert run["status"] == "done", run
    assert [s["kind"] for s in run["steps"]] == [
        "parallel", "parallel", "parallel", "select", "run", "select", "run", "filter", "bookmark",
    ]  # fmt: skip
    assert set(await marks(admin, gid, "rastro.DNSName")) == {
        "host.example", "www.example", "app.example",
    }  # fmt: skip
    assert set(await marks(admin, gid, "rastro.AS")) == {"AS64500"}
    assert set(await marks(admin, gid, "rastro.Netblock")) == {"203.0.113.0/24", "198.51.100.0/24"}
    assert set(await marks(admin, gid, "rastro.Port")) == PORTS
    assert set(await marks(admin, gid, "rastro.CVE")) == {"CVE-2099-0001", "CVE-2099-0002"}
    # solo las IP resueltas de nuevo (filtro de ámbito) llevan marcador azul
    assert await marks(admin, gid, "rastro.IPv4Address") == {"203.0.113.10": "blue"}
    for type_id in ("rastro.DNSName", "rastro.AS", "rastro.Netblock", "rastro.Port"):
        assert set((await marks(admin, gid, type_id)).values()) == {None}


async def test_ip_pivot_skips_internetdb_for_ipv6(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.IPv6Address", "2001:db8::1")
    run = await run_machine(admin, ctx, "core.ip_pivot", gid, ids)
    assert run["status"] == "done", run
    assert await entities(admin, gid, "rastro.Port") == {}
    assert await entities(admin, gid, "rastro.CVE") == {}


async def test_ip_pivot_private_ip_is_not_queried(admin: Client, ctx: dict[str, Any]) -> None:
    """Una IP privada que resuelve un nombre no se marca ni se consulta (ámbito)."""
    gid, ids = await graph_with(admin, "rastro.IPv4Address", "10.1.2.3")
    run = await run_machine(admin, ctx, "core.ip_pivot", gid, ids)
    assert run["status"] == "done", run
    assert await entities(admin, gid, "rastro.Port") == {}


async def test_cert_inventory(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, "core.cert_inventory", gid, ids)
    assert run["status"] == "done", run
    names = await marks(admin, gid, "rastro.DNSName")
    sensitive = {f"{n}.{DOMAIN}" for n in ("mail", "vpn", "dev", "test", "staging")}
    assert names == dict.fromkeys(sensitive, "orange")
    # www y api se crearon en esta ejecución y no se seleccionaron: se borran
    assert not {f"www.{DOMAIN}", f"api.{DOMAIN}"} & set(names)
    delete = [s for s in run["steps"] if s["kind"] == "delete_unselected"]
    assert len(delete) == 1 and delete[0]["outputs"] == 2
    # el dominio de partida (del usuario) se conserva y se resuelven los nombres que quedan
    assert set(await marks(admin, gid, "rastro.Domain")) == {DOMAIN}
    assert set(await marks(admin, gid, "rastro.IPv4Address")) == {"203.0.113.10"}
    # `include_expired: false`: ni old ni admin-legacy llegaron a crearse
    assert not any(n.startswith(("old.", "admin-legacy.")) for n in names)


async def test_exposed_surface(admin: Client, ctx: dict[str, Any]) -> None:
    gid, ids = await graph_with(admin, "rastro.Domain", DOMAIN)
    run = await run_machine(admin, ctx, "core.exposed_surface", gid, ids)
    assert run["status"] == "done", run
    assert await marks(admin, gid, "rastro.CVE") == {"CVE-2099-0001": "red", "CVE-2099-0002": None}
    ports = await marks(admin, gid, "rastro.Port")
    assert ports == {"22": None, "80": None, "443": None, "3389": "orange"}
    assert set(await marks(admin, gid, "rastro.IPv4Address")) == {"203.0.113.10"}
    cve = (await entities(admin, gid, "rastro.CVE"))["CVE-2099-0001"]
    assert float(cve["properties"]["cvss_score"]) >= 7
    low = (await entities(admin, gid, "rastro.CVE"))["CVE-2099-0002"]
    assert float(low["properties"]["cvss_score"]) < 7
