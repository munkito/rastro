"""Analizador de las huellas: reducción, trozos de menos de 16 KiB y expresiones descartadas."""

import json
from pathlib import Path

import pytest
from webtech_tests_helpers import GH, first_files, module, parse, second_files

from rastro_sdk.datasets import MAX_DATA_BYTES, check_record

FP = module("datasets", "fingerprints")


def _techs(recs: list) -> dict[str, dict]:  # type: ignore[type-arg]
    return {t["n"]: t for r in recs if r.key.startswith("fp:") for t in r.data["t"]}


def test_records_index_and_categories() -> None:
    recs = parse(first_files())
    keys = [r.key for r in recs]
    assert keys == ["fp:0000", "categories", "index"]  # el índice, al final
    assert all(check_record(r) is None for r in recs)
    index = recs[-1].data
    assert index["chunks"] == 1 and index["technologies"] == 7
    assert index["dropped_patterns"] == 2  # la referencia hacia atrás y la anticipación
    cats = recs[1].data["c"]
    assert cats == {
        "1": "CMS",
        "22": "Web servers",
        "27": "Programming languages",
        "34": "Databases",
        "59": "JavaScript libraries",
    }


def test_compact_keeps_only_what_can_be_checked_without_js() -> None:
    acme = _techs(parse(first_files()))["AcmeCMS"]
    assert set(acme) == {"n", "c", "w", "h", "k", "m", "i"}  # sin js, dom ni descripción
    assert acme["h"] == {"x-acme-cache": ""} and acme["k"] == {"acme_session": ""}
    assert acme["m"] == {"generator": ["^AcmeCMS(?: ([\\d.]+))?\\;version:\\1"]}
    assert acme["i"] == ["PhpLike", "SqlLike\\;confidence:50"]


def test_unsupported_regexes_are_dropped_and_the_rest_kept() -> None:
    backref = _techs(parse(first_files()))["BackrefTech"]
    assert backref["t"] == ['<meta name="backref-ok"']


def test_bad_website_and_junk_entries_are_skipped() -> None:
    techs = _techs(parse(first_files()))
    assert "w" not in techs["ProdServer"]  # javascript: no es una web
    second = _techs(parse(second_files()))
    assert set(second) == {"PhpLike", "SqlLike", "CookieGlob"}  # ni 7 ni nombre vacío
    assert second["SqlLike"] == {"n": "SqlLike", "c": [34]}  # sin patrones: solo por implies


def test_no_technologies_is_an_error(tmp_path: Path) -> None:
    empty = tmp_path / "x.json"
    empty.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="ninguna tecnología"):
        parse({f"{GH}/technologies/x.json": empty})


def test_not_an_object_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "x.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(ValueError, match="no es un objeto"):
        parse({f"{GH}/technologies/x.json": bad})


def test_oversized_file_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fp = module("datasets", "fingerprints")
    monkeypatch.setattr(fp, "MAX_FILE_BYTES", 100)
    big = tmp_path / "x.json"
    big.write_text(json.dumps({"T": {"html": ["x" * 200]}}), encoding="utf-8")
    with pytest.raises(ValueError, match="pasa de"):
        list(fp.parse({f"{GH}/technologies/x.json": big}, {}, None))


def test_many_technologies_are_split_in_chunks_under_the_limit(tmp_path: Path) -> None:
    data = {
        f"Tech{i:04d}": {"cats": [1], "html": [f"marker-{i}-" + "y" * 200], "implies": ["Otra"]}
        for i in range(800)
    }
    path = tmp_path / "x.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    recs = parse({f"{GH}/technologies/x.json": path})
    chunks = [r for r in recs if r.key.startswith("fp:")]
    assert len(chunks) > 5 and recs[-1].data["chunks"] == len(chunks)
    for r in chunks:
        assert check_record(r) is None
        size = len(json.dumps(r.data, ensure_ascii=False, separators=(",", ":")).encode())
        assert size <= MAX_DATA_BYTES
    assert len(_techs(recs)) == 800


def test_hostile_fields_are_capped(tmp_path: Path) -> None:
    hostile = {
        "Huge": {
            "cats": [1, True, "x", *range(100)],
            "html": [f"p{i}-" + "z" * 900 for i in range(500)],
            "headers": {f"H{i}": "" for i in range(500)} | {"": "x", "k" * 500: "y"},
            "meta": {"generator": [1, None, "ok"], "otro": {"no": "lista"}},
            "scriptSrc": "x" * 5000,  # más de 1.000 caracteres: fuera
            "implies": ["A"] * 100 + [7],
            "url": ["\x00nul"],
        }
    }
    path = tmp_path / "x.json"
    path.write_text(json.dumps(hostile), encoding="utf-8")
    recs = parse({f"{GH}/technologies/x.json": path})
    huge = _techs(recs)["Huge"]
    assert all(check_record(r) is None for r in recs)
    assert huge["c"] == [1, 0, 1, 2, 3, 4, 5, 6, 7, 8]  # sin bool ni texto, 10 como mucho
    assert len(huge["h"]) <= FP.MAX_PATTERNS and "" not in huge["h"]
    assert huge["m"] == {"generator": ["ok"]}
    assert "s" not in huge and "u" not in huge
    assert len(huge["i"]) == FP.MAX_LINKS
    assert 0 < len(huge["t"]) <= FP.MAX_PATTERNS  # recortado para caber en un trozo


def test_dangerous_regexes_never_reach_the_dataset(tmp_path: Path) -> None:
    data = {
        "Evil": {
            "html": ["(a+)+$", "(x+x+)+y", "(\\w)\\1", "(?<=a)b", "(?=a)", "a{1001}", "[z-a]"],
            "headers": {"X": "((((((((((a*)*)*)*)*)*)*)*)*)*)*$"},
        }
    }
    path = tmp_path / "x.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    recs = parse({f"{GH}/technologies/x.json": path})
    evil = _techs(recs)["Evil"]
    # RE2 admite las anidadas (es lineal); se descartan las que necesitan retroceso o no valen
    assert evil["t"] == ["(a+)+$", "(x+x+)+y"]
    assert recs[-1].data["dropped_patterns"] == 5
