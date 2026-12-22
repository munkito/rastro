"""Contrato de los conjuntos de datos en el SDK (F6b-1 · E1a; ADR 0015): normalización de
nombres, similitud de trigramas, registros que entrega un analizador y el lector en memoria de
`FakeContext`."""

from datetime import UTC, datetime

import pytest

from rastro_sdk.datasets import (
    MAX_ALIASES,
    MAX_DATA_BYTES,
    DatasetAccessError,
    DatasetNotReady,
    DatasetRecordError,
    DatasetRecordIn,
    check_record,
    name_score,
    normalize_name,
    record_from_dict,
    record_to_dict,
    trigram_similarity,
)
from rastro_sdk.errors import QuotaExhausted
from rastro_sdk.testing import FakeContext, FakeDatasets

# --- normalize_name ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Pérez García, Ana", "ana garcia perez"),
        ("ANA PEREZ GARCIA", "ana garcia perez"),
        ("  Ana   Pérez\tGarcía  ", "ana garcia perez"),
        ("Muñoz", "munoz"),
        ("Françoise", "francoise"),
        ("Ñandú S.L.", "l nandu s"),
        ("Straße", "strasse"),
        ("Øresund Łódź", "lodz oresund"),
        ("O'Brien", "obrien"),
        ("O\u2019Brien", "obrien"),
        ("Smith-Jones", "jones smith"),
        ("ACME (Holdings) Ltd.", "acme holdings ltd"),
        ("Agent 007", "007 agent"),
    ],
)
def test_normalize_name_latin(raw: str, expected: str) -> None:
    assert normalize_name(raw) == expected


def test_normalize_name_order_insensitive() -> None:
    assert normalize_name("Pérez García, Ana") == normalize_name("Ana Perez Garcia")
    assert normalize_name("García Pérez Ana") == normalize_name("ana, garcía pérez")


@pytest.mark.parametrize(
    "raw",
    ["Владимир Путин", "金正恩", "محمد بن سلمان", "Αλέξης Τσίπρας", "やまだ たろう"],
)
def test_normalize_name_keeps_non_latin_scripts(raw: str) -> None:
    out = normalize_name(raw)
    assert out  # nunca se queda vacío
    assert all(ch.isalnum() or ch == " " for ch in out)
    # cada letra no latina sigue en la salida (no se transcribe ni se borra); casefold, como la
    # normalización: la sigma final compara como la normal
    letters = {ch.casefold() for ch in raw if ch.isalpha()}
    assert letters <= set(out) | {" "}


def test_normalize_name_cyrillic_short_i_survives() -> None:
    # «й» no es «и»: las marcas solo se quitan tras letras latinas
    assert normalize_name("Сергей") == "сергей"


@pytest.mark.parametrize("raw", ["", "   ", ",.;-", "\x00\x01", "\u2019'`"])
def test_normalize_name_empty(raw: str) -> None:
    assert normalize_name(raw) == ""


def test_normalize_name_idempotent() -> None:
    for raw in ("Pérez García, Ana", "Владимир Путин", "ACME (Holdings) Ltd."):
        once = normalize_name(raw)
        assert normalize_name(once) == once


def test_normalize_name_drops_control_and_zero_width() -> None:
    assert normalize_name("A​na\u0000 Pé­rez") == "ana perez"


# --- similitud y puntuación -------------------------------------------------------------------


def test_trigram_similarity_like_pg_trgm() -> None:
    assert trigram_similarity("ana garcia perez", "ana garcia perez") == 1.0
    assert trigram_similarity("", "") == 0.0
    assert trigram_similarity("abc", "xyz") == 0.0
    # pg_trgm: similarity('word', 'two words') = 0.36363637
    assert trigram_similarity("word", "two words") == pytest.approx(0.3636, abs=1e-3)


def test_name_score() -> None:
    assert name_score("Pérez García, Ana", ["ANA PEREZ GARCIA"]) == 100
    assert name_score("Ana Pérez García", ["Juan López Martín"]) < 50
    near = name_score("Ana Pérez García", ["Ana Pérez Gracia"])
    assert near < 85
    assert name_score("x", []) == 0
    assert name_score("", ["ana"]) == 0


# --- registros --------------------------------------------------------------------------------


def test_record_ok_and_roundtrip() -> None:
    rec = DatasetRecordIn(
        key="EU-1", name="Ana Pérez", kind="person", aliases=("A. Pérez",), data={"list": "EU"}
    )
    assert check_record(rec) is None
    assert record_from_dict(record_to_dict(rec)) == rec


@pytest.mark.parametrize(
    ("kwargs", "field"),
    [
        ({"key": ""}, "key"),
        ({"key": "k" * 257}, "key"),
        ({"key": "a\nb"}, "key"),
        ({"name": ""}, "name"),
        ({"name": "n" * 513}, "name"),
        ({"kind": "ship"}, "kind"),
        ({"aliases": tuple("a" for _ in range(MAX_ALIASES + 1))}, "aliases"),
        ({"aliases": ("x" * 513,)}, "aliases"),
        ({"aliases": ("",)}, "aliases"),
        ({"data": {"x": "y" * MAX_DATA_BYTES}}, "data"),
        ({"data": {"x": float("nan")}}, "data"),
        ({"data": {"x": object()}}, "data"),
    ],
)
def test_record_problems_name_the_field(kwargs: dict[str, object], field: str) -> None:
    base: dict[str, object] = {"key": "k", "name": "n"}
    rec = DatasetRecordIn(**{**base, **kwargs})  # type: ignore[arg-type]
    problem = check_record(rec)
    assert problem is not None and problem.startswith(field)


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [],
        {"key": "k"},
        {"key": 1, "name": "n"},
        {"key": "k", "name": "n", "aliases": "a"},
        {"key": "k", "name": "n", "data": []},
        {"key": "k", "name": "n", "extra": 1},
    ],
)
def test_record_from_dict_rejects_bad_shapes(raw: object) -> None:
    with pytest.raises(DatasetRecordError):
        record_from_dict(raw)


# --- QuotaExhausted ---------------------------------------------------------------------------


def test_quota_exhausted() -> None:
    exc = QuotaExhausted("breaches.xposedornot", 120)
    assert exc.source == "breaches.xposedornot" and exc.retry_after == 120
    assert "breaches.xposedornot" in str(exc)
    assert QuotaExhausted("x", None).retry_after is None


# --- FakeDatasets -----------------------------------------------------------------------------

AT = datetime(2026, 12, 22, 10, 0, tzinfo=UTC)


def _sanctions() -> FakeDatasets:
    ds = FakeDatasets()
    ds.load(
        "sanctions.eu_fsf",
        [
            DatasetRecordIn(key="1", name="ANA PEREZ GARCIA", kind="person", data={"p": "X"}),
            DatasetRecordIn(key="2", name="Acme Holdings Ltd", kind="organization"),
            DatasetRecordIn(key="3", name="Juan Lopez", kind="person", aliases=("Ana Perez G",)),
        ],
        generation_at=AT,
    )
    return ds


async def test_fake_search_scores_and_kind() -> None:
    ds = _sanctions()
    hits = await ds.search("sanctions.eu_fsf", "Pérez García, Ana", kind="person")
    assert [h.key for h in hits][:1] == ["1"]
    assert hits[0].score == 100 and hits[0].generation_at == AT and hits[0].data == {"p": "X"}
    assert all(h.score >= 85 for h in hits)
    org = await ds.search("sanctions.eu_fsf", "Pérez García, Ana", kind="organization")
    assert org == []


async def test_fake_search_limit_and_threshold() -> None:
    ds = _sanctions()
    assert await ds.search("sanctions.eu_fsf", "zzz", min_score=0, limit=2) != []
    assert len(await ds.search("sanctions.eu_fsf", "zzz", min_score=0, limit=2)) == 2
    assert await ds.search("sanctions.eu_fsf", "zzz") == []
    with pytest.raises(ValueError, match="limit"):
        await ds.search("sanctions.eu_fsf", "ana", limit=0)
    with pytest.raises(ValueError, match="min_score"):
        await ds.search("sanctions.eu_fsf", "ana", min_score=101)


async def test_fake_get_and_status() -> None:
    ds = _sanctions()
    rec = await ds.get("sanctions.eu_fsf", "2")
    assert rec is not None and rec.name == "Acme Holdings Ltd" and rec.generation_at == AT
    assert await ds.get("sanctions.eu_fsf", "nope") is None
    st = await ds.status("sanctions.eu_fsf")
    assert st.ready and st.records == 3 and st.generation_at == AT and not st.stale


async def test_fake_never_downloaded() -> None:
    ds = FakeDatasets()
    st = await ds.status("infra.tor_exits")
    assert not st.ready and st.records == 0
    with pytest.raises(DatasetNotReady, match=r"infra\.tor_exits"):
        await ds.search("infra.tor_exits", "1.2.3.4")
    with pytest.raises(DatasetNotReady):
        await ds.get("infra.tor_exits", "1.2.3.4")


async def test_fake_only_declared_datasets() -> None:
    ds = _sanctions()
    ds.allowed = {"sanctions.ofac_sdn"}
    with pytest.raises(DatasetAccessError, match=r"sanctions\.eu_fsf"):
        await ds.search("sanctions.eu_fsf", "ana")
    with pytest.raises(DatasetAccessError):
        await ds.status("sanctions.eu_fsf")


def test_fake_load_rejects_bad_records() -> None:
    with pytest.raises(DatasetRecordError, match="key"):
        FakeDatasets().load("x.y", [DatasetRecordIn(key="", name="n")])


async def test_fake_context_has_datasets() -> None:
    ctx = FakeContext()
    ctx.datasets.load("infra.tor_exits", [DatasetRecordIn(key="198.51.100.7", name="198.51.100.7")])
    rec = await ctx.datasets.get("infra.tor_exits", "198.51.100.7")
    assert rec is not None and rec.kind == "other"
    ctx.datasets.mark_stale("infra.tor_exits")
    assert (await ctx.datasets.status("infra.tor_exits")).stale


@pytest.mark.parametrize("mark", ["‮", "‪", "⁦", "⁩"])
def test_bidi_override_in_name_is_a_problem(mark: str) -> None:
    rec = DatasetRecordIn(key="k1", name=f"Ana{mark}Pérez")
    assert check_record(rec) == "name: lleva caracteres de control"
