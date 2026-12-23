"""F6c-E2: fechas y registrador del RDAP, DMARC, fechas de crt.sh y `core.email.provider_kind`."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import pytest
import respx
from core_tests_helpers import PKG, spec

from rastro_sdk import InEntity
from rastro_sdk.datasets import DatasetRecordIn, check_record
from rastro_sdk.datasets_spec import load_dataset_function
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

if TYPE_CHECKING:
    from core_tests_helpers import Run

IANA = "https://data.iana.org/rdap/dns.json"
DOH = "https://cloudflare-dns.com/dns-query"
NAME = "https://rdap.verisign.com/com/v1/domain/ejemplo.com"
BOOT = {"services": [[["com"], ["https://rdap.verisign.com/com/v1/"]]]}


def rdap(events: list[Any]) -> dict[str, Any]:
    card = ["vcard", [["version", {}, "text", "4.0"], ["fn", {}, "text", "Registrador SA"]]]
    return {"events": events, "entities": [{"roles": ["registrar"], "vcardArray": card}]}


async def self_props(run: Run, body: dict[str, Any]) -> tuple[Any, list[Any]]:
    respx.get(IANA).mock(return_value=httpx.Response(200, json=BOOT))
    respx.get(NAME).mock(return_value=httpx.Response(200, json=body))
    return await _raw("core.rdap.domain", "rastro.Domain", "ejemplo.com")


async def _raw(tid: str, type_id: str, value: str, **kw: Any) -> tuple[Any, list[Any]]:
    s = spec(tid)
    async with httpx.AsyncClient() as http:
        ctx = FakeContext(limit=50, settings=s.settings_defaults(), http=http, **kw)
        if s.datasets:
            ctx.datasets.allowed = set(s.datasets)
        out = await s.func(InEntity(type_id, value, {}, "e1"), ctx)
    return ctx, list(out)


@respx.mock
async def test_rdap_escribe_fechas_y_registrador_en_el_dominio(run: Run) -> None:
    body = rdap(
        [
            {"eventAction": "registration", "eventDate": "1997-09-15T04:00:00Z"},
            {"eventAction": "expiration", "eventDate": "2028-09-14T04:00:00+02:00"},
            {"eventAction": "last changed", "eventDate": "2020-01-01T00:00:00Z"},
        ]
    )
    _, out = await self_props(run, body)
    me = out[0]
    assert (me.type_id, me.value) == ("rastro.Domain", "ejemplo.com")
    assert me.properties == {
        "registered_at": "1997-09-15T04:00:00Z",
        "expires_at": "2028-09-14T02:00:00Z",
        "registrar": "Registrador SA",
    }
    assert ("rastro.Organization", "Registrador SA") in [(e.type_id, e.value) for e in out]


@respx.mock
async def test_rdap_fecha_ilegible_se_omite(run: Run) -> None:
    body = rdap([{"eventAction": "registration", "eventDate": "ayer"}, "basura", {"x": 1}])
    _, out = await self_props(run, body)
    assert out[0].properties == {"registrar": "Registrador SA"}


@respx.mock
async def test_rdap_sin_nada_no_emite_el_dominio(run: Run) -> None:
    _, out = await self_props(run, {"entities": []})
    assert all(e.type_id != "rastro.Domain" for e in out)


@respx.mock
async def test_dmarc_en_su_etiqueta_y_ausente_sin_error(run: Run) -> None:
    respx.get(DOH, params={"type": "TXT", "name": "ejemplo.com"}).mock(
        return_value=httpx.Response(
            200, json={"Status": 0, "Answer": [{"type": 16, "data": '"v=spf1 -all"'}]}
        )
    )
    dm = respx.get(DOH, params={"type": "TXT", "name": "_dmarc.ejemplo.com"}).mock(
        return_value=httpx.Response(
            200, json={"Status": 0, "Answer": [{"type": 16, "data": '"v=DMARC1; p=none"'}]}
        )
    )
    out, _ = await run("core.dns.domain_to_txt", "rastro.Domain", "ejemplo.com")
    assert out == [
        ("rastro.Phrase", "v=spf1 -all", "TXT"),
        ("rastro.Phrase", "v=DMARC1; p=none", "TXT _dmarc"),
    ]
    assert dm.called
    dm.mock(return_value=httpx.Response(200, json={"Status": 3}))
    out, _ = await run("core.dns.domain_to_txt", "rastro.Domain", "ejemplo.com")
    assert [x[2] for x in out] == ["TXT"]
    dm.mock(return_value=httpx.Response(200, json={"Status": 2}))  # SERVFAIL solo en _dmarc
    out, _ = await run("core.dns.domain_to_txt", "rastro.Domain", "ejemplo.com")
    assert [x[2] for x in out] == ["TXT"]


@respx.mock
async def test_crtsh_primera_y_ultima_fecha(run: Run) -> None:
    rows = [
        {"name_value": "www.ejemplo.com\napi.ejemplo.com", "not_before": "2024-03-05T10:00:00"},
        {"name_value": "www.ejemplo.com", "not_before": "2022-01-09T00:00:00"},
        {"name_value": "www.ejemplo.com", "not_before": "2025-12-31T23:59:59"},
        {"name_value": "www.ejemplo.com", "not_before": "roto"},
        {"name_value": "sin.ejemplo.com"},
    ]
    respx.get("https://crt.sh/").mock(return_value=httpx.Response(200, json=rows))
    _, out = await _raw("core.crtsh.domain_to_subdomains", "rastro.Domain", "ejemplo.com")
    got = {e.value: e.properties for e in out}
    assert got["www.ejemplo.com"] == {"first_seen": "2022-01-09", "last_seen": "2025-12-31"}
    assert got["api.ejemplo.com"] == {"first_seen": "2024-03-05", "last_seen": "2024-03-05"}
    assert got["sin.ejemplo.com"] == {}


# ------------------------------------------------------------------ core.email.provider_kind

TID = "core.email.provider_kind"


async def kind(email: str, disposable: list[str] | None) -> dict[str, Any]:
    s = spec(TID)
    ctx = FakeContext(settings={}, http=None)  # type: ignore[arg-type]
    ctx.datasets.allowed = set(s.datasets)
    if disposable is not None:
        ctx.datasets.load("core.disposable_domains", [DatasetRecordIn(d, d) for d in disposable])
    out = await s.func(InEntity("rastro.EmailAddress", email, {}, "e1"), ctx)
    assert [(e.type_id, e.value) for e in out] == [("rastro.EmailAddress", email)]
    return dict(out[0].properties)


async def test_gratuito_y_desechable() -> None:
    assert await kind("a@Gmail.com", ["mailinator.com"]) == {
        "free_provider": True,
        "disposable": False,
    }
    assert await kind("a@mailinator.com", ["mailinator.com"]) == {
        "free_provider": False,
        "disposable": True,
    }
    assert (await kind("a@empresa.es", []))["free_provider"] is False


async def test_sin_conjunto_se_omite_disposable() -> None:
    assert await kind("a@gmail.com", None) == {"free_provider": True}


async def test_correo_sin_dominio_falla() -> None:
    with pytest.raises(Exception, match="dominio"):
        await kind("sin-arroba", [])


def test_manifiesto_y_lista_curada() -> None:
    s = spec(TID)
    assert s.datasets == ("core.disposable_domains",) and not s.active and not s.personal_data
    ds = next(d for d in load_manifest(PKG).manifest["datasets"] if d["id"] == "disposable_domains")
    assert ds["hosts"] == ["raw.githubusercontent.com"] and ds["enabled_by_default"] is True
    assert ds["urls"][0].endswith("/disposable-email-domains/main/disposable_email_blocklist.conf")
    free = [x for x in (PKG / "lists/free_providers.txt").read_text().split() if x]
    assert 0 < len(free) <= 60 and len(set(free)) == len(free)


def _parse(tmp_path: Path, raw: bytes) -> list[str]:
    f = tmp_path / "l.conf"
    f.write_bytes(raw)
    parse = load_dataset_function(load_manifest(PKG), "datasets/disposable.py:parse")
    recs = list(parse({"u": f}, {}, None))
    assert all(check_record(r) is None for r in recs)
    return [r.key for r in recs]


def test_analizador(tmp_path: Path) -> None:
    raw = (
        b"Mailinator.com\n# c\n\n10minutemail.net\r\nmailinator.com\n"
        b"no es dominio\n1.2.3.4\n-x.com\n"
    )
    assert _parse(tmp_path, raw) == ["mailinator.com", "10minutemail.net"]
    for junk in (b"", b"<html>503</html>", b"# nada\n"):
        with pytest.raises(ValueError, match="ningún dominio"):
            _parse(tmp_path, junk)
