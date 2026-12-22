"""Analizadores de la UE, OFAC y ONU sobre los ficheros de ejemplo y sobre entradas hostiles."""

import resource
from pathlib import Path

import pytest
from sanctions_tests_helpers import dataset_module, parse_file

from rastro_sdk.datasets import DatasetRecordIn, check_record

EU = dataset_module("eu_fsf")
OFAC = dataset_module("ofac")
UN = dataset_module("un_sc")


def by_key(dataset: str) -> dict[str, DatasetRecordIn]:
    return {r.key: r for r in parse_file(dataset)}


def test_eu_personas_y_empresas_sin_barcos() -> None:
    recs = by_key("sanctions.eu_fsf")
    assert sorted(recs) == ["9001", "9002", "9003"]  # el barco 9004 se salta
    ana = recs["9001"]
    assert (ana.name, ana.kind) == ("ANA PEREZ GARCIA", "person")
    assert ana.aliases == ("Анна Перес Гарсия", "Anita Perez")  # alfabeto no latino y compuesto
    assert ana.data == {"program": "TST", "listed_at": "2022-03-02", "ref": "EU.9001.11"}
    assert (recs["9002"].kind, recs["9002"].aliases) == ("organization", ("ZORVAK TRADING",))
    assert recs["9003"].name == "Boris Quillfeather"  # sin wholeName: nombre + apellidos


def test_ofac_sdn_y_consolidada() -> None:
    sdn = by_key("sanctions.ofac_sdn")
    assert sorted(sdn) == ["90001", "90002", "90004"]  # el barco se salta
    bank = sdn["90001"]
    assert (bank.name, bank.kind) == ("CALDERBANK", "organization")
    assert bank.aliases == ("CALDER BANK OF NOWHERE",)
    assert bank.data == {"program": "TESTPROG, OTHERPROG", "ref": "90001"}
    ana = sdn["90002"]
    assert (ana.name, ana.kind, ana.aliases) == ("Ana PEREZ GARCIA", "person", ("Anita PEREZ",))
    cons = by_key("sanctions.ofac_cons")
    assert {r.key: r.kind for r in cons.values()} == {"80001": "organization", "80002": "person"}


def test_onu_individuos_entidades_y_fechas() -> None:
    recs = by_key("sanctions.un_sc")
    ana, tariq, zorvak = recs["600001"], recs["600002"], recs["600101"]
    assert ana.name == "Ana PEREZ GARCIA" and ana.aliases == ("Анна Перес",)  # alias vacío fuera
    assert ana.data == {
        "program": "TEST Sanctions List",
        "listed_at": "2015-06-11",
        "ref": "TSi.001",
    }
    assert "listed_at" not in tariq.data  # fecha imposible: no se inventa
    assert (zorvak.kind, zorvak.name, zorvak.aliases) == (
        "organization", "Zorvak Trading Company", ("Zorvak Trade",))  # fmt: skip


def test_todos_los_registros_son_validos() -> None:
    for dataset in ("sanctions.eu_fsf", "sanctions.ofac_sdn", "sanctions.un_sc"):
        assert all(check_record(r) is None for r in parse_file(dataset))


@pytest.mark.parametrize("dataset", ["sanctions.eu_fsf", "sanctions.ofac_sdn", "sanctions.un_sc"])
@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"no es xml",
        b"<export><sanctionEntity logicalId='1'>",  # truncado
        b'<?xml version="1.0"?><otra><cosa/></otra>',
        b"<export/>",
        b"<sdnList/>",
        b"<CONSOLIDATED_LIST/>",
        b'<!DOCTYPE export [<!ENTITY a "aaaa">]><export><sanctionEntity logicalId="1"/></export>',
    ],
)
def test_otra_estructura_o_xml_roto_es_error(dataset: str, body: bytes, tmp_path: Path) -> None:
    path = tmp_path / "x.xml"
    path.write_bytes(body)
    with pytest.raises(ValueError):
        parse_file(dataset, path)


def test_entradas_sin_clave_o_nombre_se_saltan(tmp_path: Path) -> None:
    path = tmp_path / "o.xml"
    path.write_text(
        "<sdnList><sdnEntry><sdnType>Entity</sdnType><lastName>Sin uid</lastName></sdnEntry>"
        "<sdnEntry><uid>1</uid><sdnType>Entity</sdnType></sdnEntry>"
        "<sdnEntry><uid>3</uid><sdnType>Entity</sdnType><lastName>Buena</lastName></sdnEntry>"
        "</sdnList>"
    )
    assert [r.key for r in parse_file("sanctions.ofac_sdn", path)] == ["3"]


def test_alias_con_tope_y_sin_duplicados(tmp_path: Path) -> None:
    akas = "".join(f"<aka><lastName>Alias {i}</lastName></aka>" for i in range(80))
    dup = "<aka><lastName>alias 1</lastName></aka>" + "<aka><lastName>X Entity</lastName></aka>"
    path = tmp_path / "a.xml"
    path.write_text(
        f"<sdnList><sdnEntry><uid>1</uid><sdnType>Entity</sdnType><lastName>X Entity</lastName>"
        f"<akaList>{akas}{dup}</akaList></sdnEntry></sdnList>"
    )
    (rec,) = parse_file("sanctions.ofac_sdn", path)
    assert len(rec.aliases) == 50 and "X Entity" not in rec.aliases
    assert len({a.casefold() for a in rec.aliases}) == 50


def test_nombre_enorme_se_recorta(tmp_path: Path) -> None:
    path = tmp_path / "g.xml"
    path.write_text(
        f"<sdnList><sdnEntry><uid>1</uid><sdnType>Entity</sdnType><lastName>{'Ñ' * 5000}"
        "</lastName></sdnEntry></sdnList>"
    )
    (rec,) = parse_file("sanctions.ofac_sdn", path)
    assert len(rec.name) == 512 and check_record(rec) is None


def test_lectura_en_streaming_no_acumula_memoria(tmp_path: Path) -> None:
    """Unas 60.000 entradas (~25 MB) no suben la memoria máxima más de lo que cuesta un registro."""
    path = tmp_path / "grande.xml"
    with path.open("w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0"?><sdnList xmlns="urn:ofac">')
        for i in range(60_000):
            fh.write(
                f"<sdnEntry><uid>{i}</uid><firstName>Nombre{i}</firstName><lastName>Apellido{i}"
                f"</lastName><sdnType>Individual</sdnType><programList><program>P</program>"
                f"</programList><akaList><aka><uid>a{i}</uid><lastName>Otro{i}</lastName></aka>"
                f"</akaList><remarks>{'relleno ' * 40}</remarks></sdnEntry>"
            )
        fh.write("</sdnList>")
    assert path.stat().st_size > 20_000_000
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    count = sum(1 for _ in OFAC.parse({"u": path}, {}, None))
    grown_mb = (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss - before) / 1024
    assert count == 60_000 and grown_mb < 60
