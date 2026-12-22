"""F6b1-11: User-Agent con contacto solo en SEC, Wikidata y Nominatim; sin `RASTRO_CONTACT_EMAIL`
(o con uno inválido) esos transforms fallan antes de cualquier petición y nombran la variable."""

import pytest

from tests.conftest import Client
from tests.f6b1_privacy_support import (
    CONTACT,
    CONTACT_ONLY,
    INPUTS,
    dump,
    ok_json,
    run_once,
    set_contact,
    upstream,
)

NO_CONTACT = [
    "infra.mnemonic.dns_history",
    "infra.mnemonic.ip_history",
    "infra.leakix.host",
    "infra.leakix.domain",
    "infra.greynoise.ip",
    "infra.peeringdb.as_network",
    "infra.cymru.ip_to_as",
    "registries.gleif.organization",
    "vulns.epss.cve",
    "vulns.osv.cve",
    "vulns.hashlookup.hash",
    "breaches.xposedornot.email",
    "crypto.btc.address",
]
WITH_REQUESTS = [t for t in CONTACT_ONLY if not t.startswith("registries.sec")]


@pytest.mark.parametrize("tid", WITH_REQUESTS)
async def test_contact_sources_send_email_in_user_agent(
    admin: Client, monkeypatch: pytest.MonkeyPatch, tid: str
) -> None:
    """F6b1-11: con el correo, cada petición a Wikidata y Nominatim lo lleva en el User-Agent."""
    set_contact(monkeypatch, CONTACT)
    _, _, _, seen = await run_once(admin, tid)
    assert seen.count >= 1, "no hubo petición"
    for r in seen.requests:
        ua = r.headers["user-agent"]
        assert CONTACT in ua and ua.startswith("Rastro/"), ua


@pytest.mark.parametrize("tid", NO_CONTACT)
async def test_other_sources_never_receive_the_email(
    admin: Client, monkeypatch: pytest.MonkeyPatch, tid: str
) -> None:
    """F6b1-11: las demás fuentes no reciben el correo en ninguna cabecera, URL ni cuerpo."""
    set_contact(monkeypatch, CONTACT)
    _, _, _, seen = await run_once(admin, tid, ok_json({}))
    assert seen.count >= 1, f"{tid} no hizo ninguna petición"
    assert CONTACT not in seen.blob()
    assert "osint-adv" not in seen.blob()


@pytest.mark.parametrize("tid", CONTACT_ONLY)
async def test_contact_email_not_stored_in_results(
    admin: Client, monkeypatch: pytest.MonkeyPatch, tid: str
) -> None:
    """El correo de contacto del operador no acaba en entidades, procedencia ni job."""
    set_contact(monkeypatch, CONTACT)
    _, job, st, _ = await run_once(admin, tid)
    assert CONTACT not in dump([st, job])


BAD = ["", "   ", "no-es-un-correo", "a b@ejemplo.es", "a@b.es;c@d.es", "x(y)@ejemplo.es", "@x.es"]


@pytest.mark.parametrize("value", BAD)
@pytest.mark.parametrize("tid", CONTACT_ONLY)
async def test_without_valid_email_fails_before_request(
    admin: Client, monkeypatch: pytest.MonkeyPatch, tid: str, value: str
) -> None:
    """F6b1-11: sin correo válido, 0 peticiones y un error que nombra la variable."""
    set_contact(monkeypatch, value)
    _, job, _, seen = await run_once(admin, tid)
    assert seen.count == 0
    assert job["status"] == "error", job
    assert "RASTRO_CONTACT_EMAIL" in str(job["error"]), job
    assert value.strip() == "" or value not in str(job["error"])


@pytest.mark.parametrize("tid", ["infra.mnemonic.dns_history", "registries.gleif.organization"])
async def test_sources_without_contact_work_without_email(
    admin: Client, monkeypatch: pytest.MonkeyPatch, tid: str
) -> None:
    """F6b1-11: el correo solo se exige a quien lo pide: las demás fuentes funcionan sin él."""
    set_contact(monkeypatch, "")
    _, job, _, seen = await run_once(admin, tid, ok_json({}))
    assert seen.count >= 1
    assert "RASTRO_CONTACT_EMAIL" not in str(job.get("error"))


async def test_catalog_flags_contact_requirement(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F6b-1.md §5: `contact_email_required` y `contact_email_missing` en las dos listas."""
    set_contact(monkeypatch, "")
    for url in ("/api/transforms", "/api/admin/transforms"):
        body = (await admin.get(url)).json()
        items = body["transforms"] if isinstance(body, dict) else body
        by_id = {t["id"]: t for t in items}
        for tid in CONTACT_ONLY:
            assert by_id[tid]["contact_email_required"] is True, (url, tid)
            assert by_id[tid]["contact_email_missing"] is True, (url, tid)
        for tid in NO_CONTACT:
            assert by_id[tid]["contact_email_required"] is False, (url, tid)
    set_contact(monkeypatch, CONTACT)
    by_id = {t["id"]: t for t in (await admin.get("/api/transforms")).json()}
    assert by_id[CONTACT_ONLY[0]]["contact_email_missing"] is False


async def test_user_agent_has_no_header_injection(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un correo con saltos de línea no se inyecta en cabeceras: se trata como inválido."""
    set_contact(monkeypatch, "a@ejemplo.es\r\nX-Evil: 1")
    tid = "geo.nominatim.address_to_location"
    assert INPUTS[tid]
    with upstream() as seen:
        _, job, _, _ = await run_once(admin, tid)
    assert all("x-evil" not in r.headers for r in seen.requests)
    assert job["status"] == "error" or seen.count == 0
