"""Transforms `sanctions.lists.person` y `.organization` con los conjuntos cargados en memoria."""

import dataclasses
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sanctions_tests_helpers import FIXTURES, IDS, loaded_ctx, run_with, spec

from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady

PERSON = ("sanctions.lists.person", "rastro.Person")
ORG = ("sanctions.lists.organization", "rastro.Organization")


async def person(value: str, **kw: Any) -> list[Any]:
    return await run_with(*PERSON, value, loaded_ctx(**kw))


async def test_nombre_con_coma_y_acentos_encuentra_en_las_cuatro_listas_con_score_alto() -> None:
    out = await person("Pérez García, Ana")
    assert [e.value for e in out] == [
        "OFAC SDN · Ana PEREZ GARCIA",
        "ONU · Ana PEREZ GARCIA",
        "UE · ANA PEREZ GARCIA",
    ]
    assert all(e.properties["score"] >= 95 for e in out)
    assert {e.properties["list"] for e in out} == {"UE", "OFAC SDN", "ONU"}


async def test_cada_resultado_es_una_posible_coincidencia_con_sus_datos() -> None:
    out = {e.properties["list"]: e for e in await person("Ana Perez Garcia")}
    ue = out["UE"]
    assert ue.type_id == "rastro.SanctionsEntry" and ue.value == "UE · ANA PEREZ GARCIA"
    assert ue.link_label == "posible coincidencia (100)"
    assert ue.properties == {
        "entry": "UE · ANA PEREZ GARCIA",
        "list": "UE",
        "list_key": "9001",
        "score": 100,
        "program": "TST",
        "listed_at": "2022-03-02",
        "aliases": ["Анна Перес Гарсия", "Anita Perez"],
    }
    assert "listed_at" not in out["OFAC SDN"].properties  # OFAC no da fecha: no se inventa


async def test_nunca_afirma_identidad_ni_se_funde_con_la_entrada() -> None:
    out = await person("Ana Perez Garcia")
    assert out and all(e.type_id != "rastro.Person" for e in out)
    assert all(e.value != "Ana Perez Garcia" and " · " in e.value for e in out)
    assert all(e.link_label.startswith("posible coincidencia") for e in out)


async def test_nombre_parecido_pero_distinto_queda_por_debajo_del_umbral() -> None:
    assert await person("Ana Peres Gomez") == []
    assert await person("Boris Quillfield") == []


async def test_alias_en_alfabeto_no_latino() -> None:
    out = await person("Анна Перес")
    assert {e.properties["list"] for e in out} >= {"ONU"}
    assert all(e.properties["score"] >= 85 for e in out)


async def test_persona_solo_contra_individuos_y_organizacion_solo_contra_entidades() -> None:
    assert await person("Zorvak Trading Company") == []
    assert await person("Calderbank") == []
    ctx = loaded_ctx()
    assert await run_with(*ORG, "Ana Perez Garcia", ctx) == []
    for name, lst in [("Zorvak Trading Company", "ONU"), ("Zorvak Trading LLC", "UE")]:
        out = await run_with(*ORG, name, ctx)
        assert lst in {e.properties["list"] for e in out}
        assert all(e.type_id == "rastro.SanctionsEntry" for e in out)


async def test_company_tambien_entra_en_el_transform_de_organizacion() -> None:
    out = await run_with(ORG[0], "rastro.Company", "CALDERBANK", loaded_ctx())
    assert [e.value for e in out] == ["OFAC SDN · CALDERBANK"]


@pytest.mark.parametrize("bad", [59, 101, 0, -5, "85", 85.5, None, True])
async def test_umbral_fuera_de_60_a_100_es_error_de_setting(bad: Any) -> None:
    with pytest.raises(Exception, match="min_score debe ser un entero entre 60 y 100"):
        await person("Ana Perez Garcia", min_score=bad)


async def test_umbral_100_solo_deja_las_coincidencias_exactas() -> None:
    assert await person("Ana Perez Garcia", min_score=100)
    assert await person("Ana Perez Garcias", min_score=100) == []
    assert await person("Ana Perez Garcias", min_score=60)


async def test_nombre_vacio_o_enorme_es_error() -> None:
    with pytest.raises(Exception, match="no tiene nombre"):
        await person("   ")
    with pytest.raises(Exception, match="demasiado largo"):
        await person("a" * 301)


async def test_ninguna_lista_descargada_falla_y_alguna_falta_solo_avisa() -> None:
    with pytest.raises(DatasetNotReady, match="aún no se ha descargado"):
        await run_with(*PERSON, "Ana Perez Garcia", loaded_ctx(only=()))
    ctx = loaded_ctx(only=["sanctions.un_sc"])
    out = await run_with(*PERSON, "Ana Perez Garcia", ctx)
    assert [e.properties["list"] for e in out] == ["ONU"]
    assert sum("sin datos" in m for lvl, m in ctx.logs if lvl == "warning") == 3


async def test_lista_apagada_o_no_declarada_se_trata_como_ausente() -> None:
    ctx = loaded_ctx()
    ctx.datasets.allowed = {"sanctions.un_sc"}
    out = await run_with(*PERSON, "Ana Perez Garcia", ctx)
    assert [e.properties["list"] for e in out] == ["ONU"]
    ctx.datasets.allowed = set()
    with pytest.raises(DatasetAccessError):
        await run_with(*PERSON, "Ana Perez Garcia", ctx)


async def test_datos_desactualizados_avisan_con_su_fecha() -> None:
    ctx = loaded_ctx()
    old = datetime.now(UTC) - timedelta(days=10)
    ctx.datasets.load("sanctions.eu_fsf", ctx.datasets._sets["sanctions.eu_fsf"].records.values(),
                      generation_at=old)  # fmt: skip
    ctx.datasets.mark_stale("sanctions.eu_fsf")
    out = await run_with(*PERSON, "Ana Perez Garcia", ctx)
    warns = [m for lvl, m in ctx.logs if lvl == "warning"]
    assert any("UE" in m and "desactualizada" in m and old.date().isoformat() in m for m in warns)
    assert any(e.properties["list"] == "UE" for e in out)  # y sigue dando datos


async def test_token_de_la_ue_caducado_conserva_datos_y_avisa_del_fallo() -> None:
    """403 de la UE: el núcleo marca `failed` con `last_error` y deja la generación anterior."""
    ctx = loaded_ctx()
    real = ctx.datasets.status

    async def failing(dataset_id: str) -> Any:
        status = await real(dataset_id)
        if dataset_id == "sanctions.eu_fsf":
            return dataclasses.replace(status, status="failed", last_error="HTTP 403")
        return status

    ctx.datasets.status = failing  # type: ignore[method-assign]
    out = await run_with(*PERSON, "Ana Perez Garcia", ctx)
    assert {e.properties["list"] for e in out} == {"UE", "OFAC SDN", "ONU"}
    warns = [m for lvl, m in ctx.logs if lvl == "warning"]
    day = datetime.now(UTC).date().isoformat()
    assert any("UE" in m and "no se pudo actualizar" in m and day in m for m in warns)


async def test_respeta_el_limite_del_contexto_y_ordena_por_score() -> None:
    ctx = loaded_ctx(min_score=60)
    ctx.limit = 2
    out = await run_with(*PERSON, "Ana Perez Garcia", ctx)
    assert len(out) == 2
    assert [e.properties["score"] for e in out] == sorted(
        (e.properties["score"] for e in out), reverse=True
    )


def test_declaracion_de_los_transforms() -> None:
    p, o = spec(PERSON[0]), spec(ORG[0])
    assert p.personal_data is True and o.personal_data is False
    assert set(p.datasets) == set(o.datasets) == set(IDS)
    assert p.settings_defaults() == o.settings_defaults() == {"min_score": 85}
    assert p.active is False and o.active is False
    assert list(p.outputs) == list(o.outputs) == ["rastro.SanctionsEntry"]
    assert p.disclaimer and "no prueba" in p.disclaimer


def test_stub_e2e_es_copia_de_los_ficheros_de_ejemplo() -> None:
    stub = json.loads(
        (FIXTURES.parents[3] / "scripts" / "e2e" / "stub_data" / "sanctions_lists.json").read_text()
    )
    for key, name in [("eu_fsf", "eu_fsf"), ("ofac_sdn", "ofac_sdn"), ("ofac_cons", "ofac_cons"),
                      ("un_sc", "un_sc")]:  # fmt: skip
        assert stub[key] == (FIXTURES / f"{name}.xml").read_text(encoding="utf-8")
