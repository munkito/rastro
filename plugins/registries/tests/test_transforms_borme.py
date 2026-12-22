"""`registries.borme.company`: lee el conjunto en local (sin red) y devuelve cargos con fecha y provincia."""
# ruff: noqa: E501 - líneas de datos grabados (texto del BORME, JSON) y azar con semilla

from typing import Any

import pytest
import respx
from registries_tests_helpers import FIXTURES, PKG, dataset_module, run, spec

from rastro_sdk import InEntity
from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady, DatasetRecordIn
from rastro_sdk.loader import load_manifest
from rastro_sdk.testing import FakeContext

TID = "registries.borme.company"
DS = "registries.borme"
A = dataset_module("borme_acts")


def load(*names: str) -> dict[str, list[DatasetRecordIn]]:
    recs = [r for n in names for r in A.parse({n: FIXTURES / "borme" / n}, {}, None)]
    return {DS: recs}


def test_declaracion() -> None:
    s = spec(TID)
    assert s.active is False and s.personal_data is True and s.cache_ttl == 0
    assert s.datasets == (DS,) and s.source_id == "boe" and not s.rate_limit
    assert s.disclaimer and "no son oficiales" in s.disclaimer and "PDF" in s.disclaimer
    assert "no es oficial" in s.description


def test_la_fuente_exige_atribucion_del_boe() -> None:

    manifest = load_manifest(PKG).manifest
    boe = next(s for s in manifest["sources"] if s["id"] == "boe")
    assert boe["attribution"] == "Fuente de los datos: Agencia Estatal Boletín Oficial del Estado"
    assert boe["attribution_required"] is True
    borme = next(d for d in manifest["datasets"] if d["id"] == "borme")
    assert (
        borme["enabled_by_default"] is False
        and borme["mode"] == "daily"
        and borme["source"] == "boe"
    )
    assert borme["settings"]["backfill_days"] == {
        "type": "integer",
        "default": 90,
        "admin_only": True,
    }
    assert manifest["enabled_by_default"] is True  # el paquete sí; el conjunto espera al admin


@respx.mock
async def test_personas_nombradas_con_fecha_y_provincia() -> None:
    out, ctx = await run(TID, "rastro.Company", "LANFAVI SA", datasets=load("alava_2024.xml"))
    assert not respx.calls and not ctx.raws  # solo lee en local
    me, *people = out
    assert (me.type_id, me.value) == ("rastro.Company", "LANFAVI SA")
    assert [(r.type_id, r.link_label) for r in people] == [
        ("rastro.Person", "cese: Administrador solidario"),
        ("rastro.Person", "cese: Administrador solidario"),
        ("rastro.Person", "nombramiento: Administrador único"),
    ]
    first = people[0]
    assert (
        first.link_properties["date"] == "2024-01-02"
        and first.link_properties["province"] == "ARABA/ÁLAVA"
    )
    assert (
        first.link_properties["act"] == "cessation"
        and first.link_properties["role_code"] == "Adm. Solid."
    )
    assert first.link_properties["url"].endswith("BORME-A-2024-1-01") and first.link_properties[
        "pdf"
    ].endswith(".pdf")
    assert (
        first.link_properties["company"] == "LANFAVI SA"
        and first.link_properties["match_score"] == 100
    )


@respx.mock
async def test_borme_acts_es_resumen_sin_nombres() -> None:
    out, _ = await run(TID, "rastro.Company", "LANFAVI SA", datasets=load("alava_2024.xml"))
    acts = out[0].properties["borme_acts"]
    assert [a["type"] for a in acts] == ["cessation", "appointment", "other"]
    assert acts[0] == {
        "date": "2024-01-02",
        "province": "ARABA/ÁLAVA",
        "type": "cessation",
        "label": "Ceses/Dimisiones",
        "people": 2,
        "url": "https://www.boe.es/diario_borme/txt.php?id=BORME-A-2024-1-01",
        "pdf": "https://www.boe.es/borme/dias/2024/01/02/pdfs/BORME-A-2024-1-01.pdf",
    }
    assert acts[2]["text"].startswith("Cambio del Organo de Administración")
    names = [
        ap["name"]
        for r in A.parse({"x": FIXTURES / "borme" / "alava_2024.xml"}, {}, None)
        for a in r.data["acts"]
        for ap in a.get("appointments", [])
    ]
    assert names and not any(n in str(acts) for n in names)


async def test_persona_juridica_sale_como_organizacion_con_representante() -> None:
    out, _ = await run(
        TID,
        "rastro.Company",
        "TACRO PROPERTIES HOLDINGS SL",
        datasets=load("madrid_2018.xml"),
        limit=50,
    )
    orgs = [r for r in out[1:] if r.type_id == "rastro.Organization"]
    assert [(r.value, r.link_label) for r in orgs] == [
        ("ROYAL METROPOLITAN ESPAÑA SA", "cese: Administrador único")
    ]
    assert orgs[0].link_properties["represented_by"]
    kinds = {r.type_id for r in out[1:]}
    assert kinds == {"rastro.Person", "rastro.Organization"}


async def test_busca_sin_acentos_ni_mayusculas() -> None:
    out, _ = await run(TID, "rastro.Organization", "lanfavi, s.a.", datasets=load("alava_2024.xml"))
    assert len(out) > 1
    out, _ = await run(TID, "rastro.Organization", "Lanfavi  SA", datasets=load("alava_2024.xml"))
    assert len(out) > 1


async def test_nombre_distinto_no_da_nada() -> None:
    out, ctx = await run(
        TID, "rastro.Company", "Panadería Pepe SL", datasets=load("alava_2024.xml")
    )
    assert out == [] and any("sin anuncios" in m for _, m in ctx.logs)


async def test_varias_publicaciones_de_la_misma_empresa_del_mas_reciente_al_mas_antiguo() -> None:
    old = DatasetRecordIn(
        "BORME-A-2018-127-28/1", "ACME SL", "organization",
        data={"date": "2018-07-04", "province": "MADRID", "url": "https://www.boe.es/diario_borme/txt.php?id=BORME-A-2018-127-28",
              "acts": [{"type": "appointment", "label": "Nombramientos", "appointments": [{"role": "Auditor", "code": "Auditor", "name": "UNO DOS TRES", "kind": "person"}]}]},
    )  # fmt: skip
    new = DatasetRecordIn(
        "BORME-A-2024-1-28/9", "ACME SL", "organization",
        data={"date": "2024-01-02", "province": "MADRID", "url": "https://www.boe.es/diario_borme/txt.php?id=BORME-A-2024-1-28",
              "acts": [{"type": "revocation", "label": "Revocaciones", "appointments": [{"role": "Apoderado", "code": "Apoderado", "name": "CUATRO CINCO SEIS", "kind": "person"}]}]},
    )  # fmt: skip
    out, _ = await run(TID, "rastro.Company", "ACME SL", datasets={DS: [old, new]})
    assert [(r.value, r.link_label, r.link_properties["date"]) for r in out[1:]] == [
        ("CUATRO CINCO SEIS", "revocación: Apoderado", "2024-01-02"),
        ("UNO DOS TRES", "nombramiento: Auditor", "2018-07-04"),
    ]
    assert [a["date"] for a in out[0].properties["borme_acts"]] == ["2024-01-02", "2018-07-04"]


async def test_mismo_cargo_en_dos_dias_son_dos_enlaces_pero_no_se_repite_el_mismo_dia() -> None:
    def rec(key: str, day: str) -> DatasetRecordIn:
        return DatasetRecordIn(
            key, "ACME SL", "organization",
            data={"date": day, "province": "MADRID", "acts": [{"type": "reelection", "label": "Reelecciones", "appointments": [{"role": "Auditor", "code": "Auditor", "name": "UNO DOS", "kind": "person"}]}]},
        )  # fmt: skip

    ds = {DS: [rec("a/1", "2024-01-02"), rec("b/2", "2024-01-02"), rec("c/3", "2023-01-02")]}
    out, _ = await run(TID, "rastro.Company", "ACME SL", datasets=ds)
    assert [r.link_properties["date"] for r in out[1:]] == ["2024-01-02", "2023-01-02"]


async def test_tope_de_resultados_y_de_actos() -> None:
    people = [
        {"role": "Consejero", "code": "Consejero", "name": f"PERSONA {i} X", "kind": "person"}
        for i in range(80)
    ]
    recs = [
        DatasetRecordIn(
            f"b/{i}", "GRANDE SA", "organization",
            data={"date": f"2024-01-{i % 28 + 1:02d}", "province": "MADRID", "acts": [{"type": "appointment", "label": "Nombramientos", "appointments": people[:3]}]},
        )
        for i in range(70)
    ]  # fmt: skip
    out, _ = await run(TID, "rastro.Company", "GRANDE SA", datasets={DS: recs}, limit=20)
    assert len(out) == 20 and len(out[0].properties["borme_acts"]) == 50


async def test_conjunto_sin_descargar_o_ajeno() -> None:
    with pytest.raises(DatasetNotReady):
        await run(TID, "rastro.Company", "ACME SL")
    ctx = FakeContext()
    ctx.datasets.allowed = set(spec(TID).datasets)
    with pytest.raises(DatasetAccessError):
        await ctx.datasets.search("registries.sec_tickers", "x")


async def test_aviso_si_el_conjunto_esta_caducado() -> None:
    s = spec(TID)
    ctx = FakeContext(settings=s.settings_defaults())
    ctx.datasets.allowed = set(s.datasets)
    ctx.datasets.load(DS, load("alava_2024.xml")[DS])
    ctx.datasets.mark_stale(DS)
    out = await s.func(InEntity("rastro.Company", "LANFAVI SA", {}, "e1"), ctx)
    assert out and any("tres intervalos" in m for _, m in ctx.logs)


@pytest.mark.parametrize("score", [59, 101, True, "90", None])
async def test_min_score_invalido(score: Any) -> None:
    with pytest.raises(Exception, match="min_score"):
        await run(
            TID, "rastro.Company", "ACME SL", datasets=load("alava_2024.xml"), min_score=score
        )


@pytest.mark.parametrize("value", ["", "   ", "x" * 301])
async def test_nombre_invalido(value: str) -> None:
    with pytest.raises(Exception, match="nombre"):
        await run(TID, "rastro.Company", value, datasets=load("alava_2024.xml"))


async def test_acto_con_datos_raros_en_el_conjunto_no_revienta() -> None:
    rec = DatasetRecordIn(
        "k/1",
        "RARA SL",
        "organization",
        data={
            "acts": [
                {"type": "appointment", "appointments": [{"name": "X Y"}]},
                {"type": "nuevo", "appointments": [{"name": "A B"}]},
                {},
            ],
            "date": 5,
        },
    )
    out, _ = await run(TID, "rastro.Company", "RARA SL", datasets={DS: [rec]})
    assert [(r.value, r.link_label) for r in out[1:]] == [("X Y", "nombramiento: ")]
