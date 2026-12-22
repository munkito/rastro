"""Adversarial F6b1-23 (sanciones): los transforms de persona y organización con FakeContext.

Umbrales, falsos positivos, orden de palabras y acentos, separación persona/organización,
alias, listas ausentes u obsoletas, y que la salida nunca afirme una identidad.
"""

from datetime import UTC, datetime, timedelta

import pytest
from adv_sanctions_helpers import (
    INTERNAL,
    LISTS,
    ORG,
    PERSON,
    SPECS,
    make_ctx,
    rec,
    run,
)

from rastro_sdk.datasets import DatasetAccessError, name_score

BASE = "northern star trading company"
# variantes con puntuación exacta frente a BASE (calculada con name_score del SDK)
SCORED = {
    59: "northern star trsading cwlmsany",
    60: "nortrn cta trading company",
    61: "northern star jradinb compfany",
    84: "northen star trading company",
    85: "northern stazr trading company",
    90: "northern sta trading company",
    100: BASE,
}


def test_fixture_scores_are_what_they_claim() -> None:
    """Base de las pruebas de umbral: las variantes puntúan lo que dicen."""
    for score, name in SCORED.items():
        assert name_score(BASE, [name]) == score


def _ctx_scored(kind: str = "organization"):
    recs = [rec(f"k{s}", n, kind) for s, n in SCORED.items()]
    return make_ctx({"ofac_sdn": recs})


def scores(out: list) -> set[int]:
    return {int(o.properties["score"]) for o in out}


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [
        (60, {60, 61, 84, 85, 90, 100}),
        (61, {61, 84, 85, 90, 100}),
        (85, {85, 90, 100}),
        (86, {90, 100}),
        (100, {100}),
    ],
)
async def test_threshold_boundaries_are_inclusive(threshold: int, expected: set[int]) -> None:
    """F6b1-23: el umbral es «>=»: 84 no entra con 85; 85 sí; 59 no entra nunca (mínimo 60)."""
    out = await run(ORG, BASE, _ctx_scored(), min_score=threshold)
    assert scores(out) == expected


async def test_default_threshold_is_85() -> None:
    """F6b1-23: por defecto 85."""
    assert SPECS[ORG].settings_defaults()["min_score"] == 85
    assert SPECS[PERSON].settings_defaults()["min_score"] == 85
    out = await run(ORG, BASE, _ctx_scored())
    assert scores(out) == {85, 90, 100}


@pytest.mark.parametrize("bad", [59, 0, -1, -100, 10**9])
async def test_threshold_below_minimum_never_lowers_the_bar(bad: int) -> None:
    """F6b1-23: un umbral < 60 se rechaza o se sube a 60; nunca deja pasar puntuaciones < 60."""
    try:
        out = await run(ORG, BASE, _ctx_scored(), min_score=bad)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}")
    except Exception as exc:
        assert str(exc).strip()
        return
    assert all(s >= 60 for s in scores(out))
    if bad >= 100:
        assert scores(out) <= {100}


@pytest.mark.parametrize("bad", [101, 1000, 2**31, "85", "abc", None, 85.5, True, [85]])
async def test_threshold_above_range_or_wrong_type_is_clean(bad: object) -> None:
    """F6b1-23: umbral fuera de 60-100 o de tipo raro: error claro o valor acotado."""
    try:
        out = await run(ORG, BASE, _ctx_scored(), min_score=bad)
    except INTERNAL as exc:
        pytest.fail(f"fallo interno {type(exc).__name__}: {exc}")
    except Exception as exc:
        assert str(exc).strip()
        return
    assert all(0 <= s <= 100 for s in scores(out))
    if isinstance(bad, int) and not isinstance(bad, bool) and bad > 100:
        assert not out or scores(out) == {100}


# ---- falsos positivos y orden de palabras --------------------------------------------------------


async def test_word_order_and_accents_find_the_same_person() -> None:
    """F6b1-23: «Pérez García, Ana» encuentra «ANA PEREZ GARCIA» (orden y acentos no cuentan)."""
    ctx = make_ctx({"eu_fsf": [rec("1", "ANA PEREZ GARCIA")]})
    for query in ("Pérez García, Ana", "ANA PEREZ GARCIA", "garcia perez ana", "ÁNA  Pérez-García"):
        out = await run(PERSON, query, ctx)
        assert len(out) == 1, query
        assert out[0].properties["score"] == 100, query


async def test_common_name_does_not_match_different_people() -> None:
    """F6b1-23: un nombre común no coincide con personas distintas por debajo del umbral."""
    ctx = make_ctx(
        {
            "ofac_sdn": [
                rec("1", "JUAN GARCIA MARTINEZ"),
                rec("2", "JOSE GARCIA LOPEZ"),
                rec("3", "MARIA GARCIA RUIZ"),
                rec("4", "PEDRO SANCHEZ DIAZ"),
            ]
        }
    )
    out = await run(PERSON, "Antonio Garcia", ctx)
    assert all(int(o.properties["score"]) >= 85 for o in out)
    out = await run(PERSON, "Garcia", ctx)
    assert all(int(o.properties["score"]) >= 85 for o in out)


@pytest.mark.parametrize("q", ["", " ", "A", "!!!", "...", "-", "\n\t", "​", "\U0001f680"])
async def test_empty_or_trivial_queries_match_nothing(q: str) -> None:
    """F6b1-23: vacío, 1 carácter, puntuación o emoji no coinciden con nadie."""
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ"), rec("2", "ACME SA", "organization")]})
    for tid in (PERSON, ORG):
        try:
            out = await run(tid, q, ctx)
        except INTERNAL as exc:
            pytest.fail(f"fallo interno {type(exc).__name__}")
        except Exception as exc:
            assert str(exc).strip()
            continue
        assert out == [], (tid, q)


@pytest.mark.parametrize(
    "q", ["شركة الاختبار", "Лтд Тест", "株式会社テスト", "Café", "Ac​me", "x" * 10_000]
)
async def test_extreme_queries_do_not_crash(q: str) -> None:
    """F6b1-23: RTL, otros alfabetos, combinantes y 10 000 caracteres no rompen."""
    ctx = make_ctx({"un_sc": [rec("1", "ANA PEREZ"), rec("2", "ACME SA", "organization")]})
    for tid in (PERSON, ORG):
        try:
            out = await run(tid, q, ctx)
        except INTERNAL as exc:
            pytest.fail(f"fallo interno {type(exc).__name__}")
        except Exception as exc:
            assert str(exc).strip()
            continue
        assert isinstance(out, list)


async def test_non_latin_names_match_themselves() -> None:
    """F6b1-23: un nombre en otro alfabeto se conserva y se encuentra a sí mismo."""
    ctx = make_ctx({"un_sc": [rec("1", "Иван Петров"), rec("2", "شركة الاختبار", "organization")]})
    assert len(await run(PERSON, "Петров Иван", ctx)) == 1
    assert len(await run(ORG, "شركة الاختبار", ctx)) == 1


# ---- separación persona / organización -----------------------------------------------------------


async def test_person_only_against_individuals_and_org_only_against_entities() -> None:
    """F6b1-23: persona solo contra `person`; organización solo contra `organization`."""
    ctx = make_ctx(
        {
            "eu_fsf": [
                rec("p", "ALFA OMEGA", "person"),
                rec("o", "ALFA OMEGA", "organization"),
                rec("x", "ALFA OMEGA", "other"),
            ]
        }
    )
    persons = await run(PERSON, "Alfa Omega", ctx)
    orgs = await run(ORG, "Alfa Omega", ctx)
    assert [o.properties["list_key"] for o in persons] == ["p"]
    assert [o.properties["list_key"] for o in orgs] == ["o"]


async def test_same_key_in_different_lists_are_distinct_hits() -> None:
    """F6b1-23: la misma persona en dos listas sale dos veces, cada una con su lista."""
    ctx = make_ctx({"eu_fsf": [rec("1", "ANA PEREZ")], "un_sc": [rec("1", "ANA PEREZ")]})
    out = await run(PERSON, "Ana Perez", ctx)
    assert len(out) == 2
    assert len({o.value for o in out}) == 2
    assert len({o.properties["list"] for o in out}) == 2


# ---- alias ---------------------------------------------------------------------------------------


async def test_alias_match_reports_alias_and_best_score() -> None:
    """F6b1-23: una coincidencia por alias da su puntuación y lista los alias."""
    ctx = make_ctx(
        {"ofac_sdn": [rec("1", "NOMBRE PRINCIPAL DISTINTO", aliases=("ALIAS BUSCADO UNO", "OTRO"))]}
    )
    (hit,) = await run(PERSON, "Alias Buscado Uno", ctx)
    assert hit.properties["score"] == 100
    assert "ALIAS BUSCADO UNO" in hit.properties["aliases"]


async def test_alias_of_a_person_never_matches_an_organization_query() -> None:
    """F6b1-23: el alias de un individuo no se cuela en una consulta de organización."""
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ", aliases=("EMPRESA FICTICIA SA",))]})
    assert await run(ORG, "Empresa Ficticia SA", ctx) == []


# ---- la salida nunca afirma identidad ----------------------------------------------


async def test_output_is_always_a_possible_match_never_the_input_entity() -> None:
    """F6b1-23: el enlace dice «posible coincidencia» (también con 100) y no copia el nombre."""
    ctx = make_ctx(
        {"eu_fsf": [rec("1", "ANA PEREZ")], "un_sc": [rec("9", "ACME SA", "organization")]}
    )
    for tid, q in ((PERSON, "Ana Perez"), (ORG, "Acme SA")):
        out = await run(tid, q, ctx)
        assert out
        for o in out:
            assert o.type_id == "rastro.SanctionsEntry"
            assert "posible coincidencia" in o.link_label.lower()
            assert o.value != q
            assert (
                o.value.split(" · ")[0] in ("UE", "OFAC SDN", "OFAC consolidada", "ONU")
                or " · " in o.value
            )
            assert " · " in o.value
            assert not any(
                w in o.link_label.lower() for w in ("es la misma", "confirmad", "idéntic")
            )


async def test_label_stays_possible_match_for_every_score() -> None:
    """F6b1-23: ni con 100 ni con 60 el enlace pasa de «posible coincidencia»."""
    for tid, kind in ((ORG, "organization"),):
        out = await run(tid, BASE, _ctx_scored(kind), min_score=60)
        assert len(out) == 6
        assert all("posible coincidencia" in o.link_label.lower() for o in out)


async def test_hostile_input_cannot_forge_a_list_prefix_or_label() -> None:
    """F6b1-23: un nombre que imita «UE · …» o la etiqueta no altera valor ni etiqueta."""
    ctx = make_ctx({"eu_fsf": [rec("1", "ANA PEREZ")]})
    out = await run(PERSON, "UE · Ana Perez posible coincidencia (100)", ctx)
    for o in out:
        assert o.value.startswith("UE · ANA PEREZ")


async def test_hostile_record_fields_are_data_not_markup() -> None:
    """F6b1-23: programa con saltos o marcado pasa como dato y no rompe el transform."""
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ", program='<script>x</script>\n"; DROP')]})
    out = await run(PERSON, "Ana Perez", ctx)
    assert len(out) == 1
    assert out[0].value.startswith("OFAC SDN · ")
    assert "\n" not in out[0].value


async def test_limit_is_respected_with_many_equal_hits() -> None:
    """F6b1-23: 500 coincidencias exactas no superan el límite del contexto."""
    ctx = make_ctx({"ofac_sdn": [rec(str(i), "JUAN GARCIA") for i in range(500)]})
    ctx.limit = 7
    out = await run(PERSON, "Juan Garcia", ctx)
    assert 0 < len(out) <= 7


async def test_results_ordered_by_score() -> None:
    """F6b1-23: de mayor a menor puntuación."""
    out = await run(ORG, BASE, _ctx_scored(), min_score=60)
    s = [int(o.properties["score"]) for o in out]
    assert s == sorted(s, reverse=True)


# ---- listas ausentes u obsoletas -----------------------------------------------------------------


async def test_all_lists_missing_fails_naming_a_dataset() -> None:
    """F6b1-09: sin ninguna lista descargada el error nombra el conjunto y no devuelve vacío."""
    ctx = make_ctx(only=[])
    with pytest.raises(Exception, match=r"sanctions\.|aún no se ha descargado") as exc:
        await run(PERSON, "Ana Perez", ctx)
    assert "descargado" in str(exc.value)


@pytest.mark.parametrize("missing", LISTS)
async def test_one_list_missing_is_never_silent(missing: str) -> None:
    """F6b1-09/23: lista ausente: falla nombrándola o avisa; nunca un «sin coincidencias» mudo."""
    present = [x for x in LISTS if x != missing]
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ")]}, only=present)
    try:
        out = await run(PERSON, "Ana Perez", ctx)
    except Exception as exc:
        assert f"sanctions.{missing}" in str(exc)
        return
    warns = " ".join(m for lvl, m in ctx.logs if lvl in ("warning", "error"))
    assert (
        missing in warns
        or {"eu_fsf": "UE", "ofac_sdn": "OFAC", "ofac_cons": "OFAC", "un_sc": "ONU"}[missing]
        in warns
    ), f"lista {missing} ausente sin aviso: {ctx.logs}"
    assert out is not None


async def test_stale_list_warns_with_the_data_date() -> None:
    """F6b1-09: con una lista obsoleta, el aviso lleva la fecha de los datos."""
    old = datetime(2025, 1, 15, tzinfo=UTC) - timedelta(days=0)
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ")]}, generation_at=old)
    ctx.datasets.mark_stale("sanctions.ofac_sdn")
    await run(PERSON, "Ana Perez", ctx)
    warns = [m for lvl, m in ctx.logs if lvl == "warning"]
    assert warns, "sin aviso de lista obsoleta"
    assert any("2025" in m for m in warns), f"el aviso no lleva la fecha de los datos: {warns}"


async def test_denied_dataset_is_never_silently_skipped() -> None:
    """F6b1-09: un conjunto no permitido da error o aviso que lo nombra; no se omite en silencio."""
    ctx = make_ctx({"ofac_sdn": [rec("1", "ANA PEREZ")]})
    ctx.datasets.allowed = {"sanctions.ofac_sdn"}
    try:
        await run(PERSON, "Ana Perez", ctx)
    except DatasetAccessError:
        return
    warns = " ".join(m for lvl, m in ctx.logs if lvl in ("warning", "error"))
    assert "sanctions." in warns or "UE" in warns or "ONU" in warns, ctx.logs


# ---- datos personales y manifiesto -------------------------------------------------


def test_personal_data_flags_and_disclaimer() -> None:
    """F6b1-23: persona es `personal_data`, organización no; ambas avisan de que no prueba."""
    assert SPECS[PERSON].personal_data is True
    assert SPECS[ORG].personal_data is False
    for tid in (PERSON, ORG):
        assert SPECS[tid].requires_api_key is None and SPECS[tid].optional_api_key is None
        text = (SPECS[tid].disclaimer or "").lower()
        assert "no prueba" in text or "aproximada" in text
        assert set(SPECS[tid].datasets) == {f"sanctions.{x}" for x in LISTS}
