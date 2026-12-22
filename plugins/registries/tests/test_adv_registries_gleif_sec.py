"""Adversarial F6b1-21 (GLEIF y SEC): cadenas circulares y profundas, URLs y respuestas hostiles.

Sin ver la implementación: GLEIF falso con grafo de matrices (adv_gleif_helpers) y SEC con el
conjunto `registries.sec_tickers` cargado en FakeContext a través del analizador declarado.
"""

import json
import tempfile
from pathlib import Path

import httpx
import pytest
from adv_gleif_helpers import GleifWorld, lei, record
from adv_registries_helpers import PKG, run_or_reject, run_transform

from rastro_sdk.datasets_spec import load_dataset_function
from rastro_sdk.testing import FakeContext

GLEIF = "registries.gleif.organization"
SEC = "registries.sec.organization"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"


def _tickers(raw: object) -> list:
    parse = load_dataset_function(PKG, "datasets/sec_tickers.py:parse")
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "t.json"
        f.write_text(raw if isinstance(raw, str) else json.dumps(raw), encoding="utf-8")
        return list(parse({TICKERS_URL: f}, {}, None))


def _sec_ctx(raw: object | None = None) -> FakeContext:
    ctx = FakeContext()
    raw = raw or {
        "0": {"cik_str": 320193, "ticker": "AAA", "title": "Alfa Industrias Inc."},
        "1": {"cik_str": 789019, "ticker": "BBB", "title": "BETA SISTEMAS CORP"},
    }
    ctx.datasets.load("registries.sec_tickers", _tickers(raw))
    return ctx


# ---- GLEIF: cadenas ----------------------------------------------------------------------------


async def test_gleif_two_node_cycle_terminates_and_warns() -> None:
    """F6b1-21: A -> B -> A se corta con aviso, sin bucle y con pocas peticiones."""
    a, b = lei(1), lei(2)
    world = GleifWorld(a, {a: b, b: a}, {a: b, b: a})
    out, ctx, seen = await run_transform(GLEIF, "Acme", world)
    assert len(seen) <= 12
    assert any(lvl in ("warning", "error") for lvl, _ in ctx.logs)
    parents = [o for o in out if o.link_label.startswith("matriz")]
    assert all(o.properties.get("lei") != a for o in parents), "la empresa es su propia matriz"


async def test_gleif_self_parent_is_not_linked_to_itself() -> None:
    """F6b1-21: una entidad que se declara su propia matriz no genera un enlace a sí misma."""
    a = lei(1)
    world = GleifWorld(a, {a: a}, {a: a})
    out, _, seen = await run_transform(GLEIF, "Acme", world)
    assert len(seen) <= 12
    assert not [o for o in out if o.link_label.startswith("matriz")]


async def test_gleif_long_cycle_is_cut() -> None:
    """F6b1-21: un ciclo de 50 entidades termina y no repite ninguna matriz."""
    leis = [lei(i) for i in range(1, 51)]
    direct = {leis[i]: leis[(i + 1) % 50] for i in range(50)}
    world = GleifWorld(leis[0], direct, dict(direct))
    out, _, seen = await run_transform(GLEIF, "Acme", world)
    assert len(seen) <= 60
    values = [(o.type_id, o.properties.get("lei")) for o in out if o.properties.get("lei")]
    assert len(values) == len(set(values))


async def test_gleif_deep_chain_bounded_requests() -> None:
    """F6b1-21: una cadena de 2000 niveles no hace miles de peticiones ni se cuelga."""
    leis = [lei(i) for i in range(1, 2001)]
    direct = {leis[i]: leis[i + 1] for i in range(1999)}
    ultimate = {x: leis[-1] for x in leis[:-1]}
    world = GleifWorld(leis[0], direct, ultimate)
    out, _, seen = await run_transform(GLEIF, "Acme", world)
    assert len(seen) <= 15, f"{len(seen)} peticiones"
    parents = [o for o in out if o.link_label.startswith("matriz")]
    assert len(parents) <= 2


async def test_gleif_direct_and_ultimate_labels_distinct() -> None:
    """F6b1-21: matriz directa y última salen con enlaces distintos."""
    a, b, c = lei(1), lei(2), lei(3)
    world = GleifWorld(a, {a: b, b: c}, {a: c, b: c})
    out, _, _ = await run_transform(GLEIF, "Acme", world)
    labels = [o.link_label for o in out if o.type_id == "rastro.Organization" and o.link_label]
    assert len(labels) == len(set(labels))
    assert any("directa" in x for x in labels)
    assert any("ltima" in x for x in labels)


@pytest.mark.parametrize("host", ["http://169.254.169.254/latest", "https://evil.example/x"])
async def test_gleif_never_follows_links_to_other_hosts(host: str) -> None:
    """F6b1-21: un enlace `lei-record` hacia otro host no se sigue (SSRF)."""
    a = lei(1)
    rec = record(a, "Acme", direct=lei(2))
    rec["relationships"]["direct-parent"]["links"]["lei-record"] = host
    rec["relationships"]["ultimate-parent"] = rec["relationships"]["direct-parent"]
    out, _, seen = await run_transform(
        GLEIF, "Acme", lambda r: httpx.Response(200, json={"data": [rec]})
    )
    assert {r.url.host for r in seen} <= {"api.gleif.org"}
    assert isinstance(out, list)


@pytest.mark.parametrize(
    "name",
    [
        "Acme&page[size]=1000",
        "Acme]&filter[lei]=X",
        "Acme#frag",
        "A/../../x",
        "Acme\n\rX-Evil: 1",
        "50%",
    ],
)
async def test_gleif_name_stays_one_query_value(name: str) -> None:
    """F6b1-21: el nombre viaja en `params`: no añade parámetros ni cambia la ruta."""
    _, _, seen = await run_transform(GLEIF, name, lambda r: httpx.Response(200, json={"data": []}))
    for req in seen:
        assert req.url.host == "api.gleif.org"
        assert req.url.path == "/api/v1/lei-records"
        keys = set(req.url.params.keys())
        assert keys <= {"filter[entity.legalName]", "filter[fulltext]", "page[size]"}
        assert req.url.params.get("page[size]") in (None, "10", "5", "20")
        assert "\n" not in str(req.url) and "\r" not in str(req.url)


@pytest.mark.parametrize("name", ["", "   ", "A", "!!!", "é" * 10_000, "شركة", "\U0001f680"])
async def test_gleif_extreme_names_do_not_crash(name: str) -> None:
    """F6b1-21: nombres extremos: rechazo con mensaje o sin resultados, nunca un fallo interno."""
    out, seen, _ = await run_or_reject(
        GLEIF, name, lambda r: httpx.Response(200, json={"data": []})
    )
    assert out == []
    for req in seen:
        assert len(str(req.url)) < 70_000


@pytest.mark.parametrize(
    "payload",
    [
        {"data": [{}]},
        {"data": [{"id": None, "attributes": None}]},
        {"data": [{"attributes": {"entity": {"legalName": None}}}]},
        {"data": [{"attributes": {"lei": 123, "entity": {"legalAddress": "x"}}}]},
        {"data": "no"},
        {"data": None},
        [],
        "texto",
    ],
)
async def test_gleif_malformed_json_does_not_crash(payload: object) -> None:
    """F6b1-21: JSON:API incompleto o con tipos erróneos no produce un fallo interno."""
    out, _, _ = await run_or_reject(GLEIF, "Acme", lambda r: httpx.Response(200, json=payload))
    assert isinstance(out, list)


# ---- SEC -------------------------------------------------------------------------------------


def _filings(n: int) -> dict:
    return {
        "name": "Alfa Industrias",
        "tickers": ["AAA"],
        "sic": "3571",
        "filings": {
            "recent": {
                "form": ["10-K"] * n,
                "accessionNumber": [f"0001-{i}" for i in range(n)],
                "filingDate": ["2024-01-01"] * n,
                "primaryDocument": ["a.htm"] * n,
            }
        },
    }


async def test_sec_limits_recent_filings_to_twenty() -> None:
    """F6b1-21: de 5000 presentaciones solo salen las 20 últimas."""
    out, _, seen = await run_transform(
        SEC,
        "Alfa Industrias Inc",
        lambda r: httpx.Response(200, json=_filings(5000)),
        ctx=_sec_ctx(),
    )
    assert seen and all(r.url.host == "data.sec.gov" for r in seen)
    recent = [v for o in out for k, v in o.properties.items() if k == "recent_filings"]
    assert recent and all(len(v) <= 20 for v in recent)


async def test_sec_no_match_makes_no_sec_request() -> None:
    """F6b1-21: un nombre sin parecido en el conjunto no consulta a la SEC ni da CIK."""
    out, _, seen = await run_transform(
        SEC,
        "Banco Completamente Distinto",
        lambda r: httpx.Response(200, json=_filings(3)),
        ctx=_sec_ctx(),
    )
    assert not seen
    assert not [o for o in out if o.properties.get("cik")]


async def test_sec_match_score_never_below_threshold() -> None:
    """F6b1-21 (plan D1): solo se acepta una coincidencia con puntuación de al menos 90."""
    for name in ("Alfa Industria", "Alfa", "Alfa Industrias Incorporated Holdings"):
        out, _, _ = await run_transform(
            SEC, name, lambda r: httpx.Response(200, json=_filings(1)), ctx=_sec_ctx()
        )
        for o in out:
            if o.properties.get("cik"):
                assert o.properties.get("sec_match_score", 0) >= 90


async def test_sec_403_without_contact_is_not_silent() -> None:
    """F6b1-11: si la SEC contesta 403 (User-Agent sin contacto) no se presenta como «sin datos»."""
    out, seen, exc = await run_or_reject(
        SEC, "Alfa Industrias Inc", lambda r: httpx.Response(403, text="Forbidden"), ctx=_sec_ctx()
    )
    assert seen
    assert exc is not None or out, "403 de la SEC tragado sin error"


async def test_sec_dataset_missing_says_so() -> None:
    """F6b1-09: sin descargar `sec_tickers`, el error lo dice y no hace peticiones."""
    _, seen, exc = await run_or_reject(SEC, "Alfa", lambda r: httpx.Response(200, json={}))
    assert not seen
    assert exc is not None and "registries.sec_tickers" in str(exc)


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"filings": None},
        {"filings": {"recent": None}},
        {"filings": {"recent": {"form": ["10-K"], "accessionNumber": [], "filingDate": None}}},
        {"tickers": "AAA", "sic": None, "name": None},
        [],
    ],
)
async def test_sec_malformed_submissions_do_not_crash(payload: object) -> None:
    """F6b1-21: submissions incompleto no produce KeyError/TypeError."""
    out, _, _ = await run_or_reject(
        SEC, "Alfa Industrias Inc", lambda r: httpx.Response(200, json=payload), ctx=_sec_ctx()
    )
    assert isinstance(out, list)


# ---- analizador del conjunto sec_tickers ---------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        "no es json",
        "",
        "[]",
        "null",
        '{"0": null}',
        '{"0": {"cik_str": "abc", "ticker": "X", "title": "T"}}',
        '{"0": {"cik_str": -5, "ticker": "X", "title": "T"}}',
        '{"0": {"cik_str": 1e400, "ticker": "X", "title": "T"}}',
        '{"0": {"cik_str": 12345678901234567890, "ticker": "X", "title": "T"}}',
        '{"0": {"cik_str": 1, "ticker": null, "title": null}}',
        '{"0": {"cik_str": 1, "ticker": "X", "title": "' + "A" * 5000 + '"}}',
        '{"0": {"cik_str": 1, "ticker": "X", "title": "con\\u0000control"}}',
    ],
)
def test_sec_tickers_parser_hostile_input_is_clean(raw: str) -> None:
    """F6b1-21/F6b1-06: el analizador no lanza fallos internos y todo lo que emite es válido."""
    from rastro_sdk.datasets import check_record

    try:
        recs = _tickers(raw)
    except (ValueError, json.JSONDecodeError):
        return
    for r in recs:
        assert check_record(r) is None
        cik = str(r.data.get("cik", ""))
        assert cik.isdigit() and len(cik) == 10


def test_sec_tickers_parser_duplicate_cik_keeps_unique_keys() -> None:
    """F6b1-21: el mismo CIK con varios tickers no duplica claves."""
    recs = _tickers(
        {
            "0": {"cik_str": 1, "ticker": "A", "title": "Uno"},
            "1": {"cik_str": 1, "ticker": "B", "title": "Uno"},
        }
    )
    keys = [r.key for r in recs]
    assert len(keys) == len(set(keys))
