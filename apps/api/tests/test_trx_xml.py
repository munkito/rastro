"""Adaptador TRX (F6 · E4): petición XML, respuesta, equivalencias de tipos y XML hostil."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import yaml

from rastro_api.core.transforms.trx_run import request_body, trx_run_url
from rastro_api.core.transforms.trx_types import RASTRO_TO_TRX, TRX_TO_RASTRO, to_rastro, to_trx
from rastro_api.core.transforms.trx_xml import (
    MAX_DEPTH,
    MAX_RESPONSE_BYTES,
    TrxError,
    TrxServerError,
    build_request,
    parse_response,
)
from rastro_sdk import InEntity
from tests.trx_fixtures import entity_xml, response_xml, ui


def test_peticion_con_la_estructura_trx() -> None:
    body = build_request(
        trx_type="maltego.Domain",
        value="example.com",
        fields={"nota": "a<b", "puertos": [80, 443], "activo": True},
        settings={"fallar": False, "n": 3},
        limit=12,
    )
    assert body.startswith(b"<?xml")
    root = ET.fromstring(body)  # noqa: S314 (XML propio)
    assert root.tag == "MaltegoMessage"
    [req] = list(root)
    assert req.tag == "MaltegoTransformRequestMessage"
    assert [c.tag for c in req] == ["Entities", "Limits", "TransformFields"]
    [entity] = req.findall("Entities/Entity")
    assert entity.get("Type") == "maltego.Domain"
    assert (entity.findtext("Value"), entity.findtext("Weight")) == ("example.com", "100")
    fields = {
        f.get("Name"): (f.get("DisplayName"), f.text)
        for f in entity.findall("AdditionalFields/Field")
    }
    assert fields == {
        "nota": ("nota", "a<b"),
        "puertos": ("puertos", "[80, 443]"),
        "activo": ("activo", "true"),
    }
    limits = req.find("Limits")
    assert limits is not None and limits.attrib == {"SoftLimit": "12", "HardLimit": "12"}
    settings = {f.get("Name"): f.text for f in req.findall("TransformFields/Field")}
    assert settings == {"fallar": "false", "n": "3"}


def test_peticion_desde_una_entidad_de_rastro() -> None:
    body = request_body(InEntity("rastro.SHA256Hash", "ab" * 32, {"x": None}), {}, 5)
    root = ET.fromstring(body)  # noqa: S314 (XML propio)
    entity = root.find("MaltegoTransformRequestMessage/Entities/Entity")
    assert entity is not None and entity.get("Type") == "maltego.Hash"
    assert entity.findall("AdditionalFields/Field") == []  # las propiedades None no se mandan
    body = request_body(InEntity("rastro.CVE", "CVE-2024-1"), {}, 5)
    entity = ET.fromstring(body).find("MaltegoTransformRequestMessage/Entities/Entity")  # noqa: S314
    assert entity is not None and entity.get("Type") == "maltego.Phrase"
    [f] = entity.findall("AdditionalFields/Field")
    assert (f.get("Name"), f.text) == ("rastro_type", "rastro.CVE")


def test_url_del_transform() -> None:
    assert trx_run_url("https://h/trx/", "Dom.To-IP_1") == "https://h/trx/run/Dom.To-IP_1"


@pytest.mark.parametrize(
    ("trx", "rastro"),
    [
        ("maltego.Domain", "rastro.Domain"),
        ("maltego.DNSName", "rastro.DNSName"),
        ("maltego.IPv4Address", "rastro.IPv4Address"),
        ("maltego.IPv6Address", "rastro.IPv6Address"),
        ("maltego.URL", "rastro.URL"),
        ("maltego.Website", "rastro.Website"),
        ("maltego.EmailAddress", "rastro.EmailAddress"),
        ("maltego.PhoneNumber", "rastro.PhoneNumber"),
        ("maltego.Person", "rastro.Person"),
        ("maltego.Alias", "rastro.Alias"),
        ("maltego.Phrase", "rastro.Phrase"),
        ("maltego.Hash", "rastro.Hash"),
        ("maltego.AS", "rastro.AS"),
        ("maltego.Netblock", "rastro.Netblock"),
        ("maltego.Organization", "rastro.Organization"),
        ("maltego.Company", "rastro.Company"),
        ("maltego.Location", "rastro.Location"),
    ],
)
def test_equivalencias_en_los_dos_sentidos(trx: str, rastro: str) -> None:
    assert to_rastro(trx) == (rastro, {})
    assert to_trx(rastro) == (trx, {})


def test_equivalencias_solo_a_tipos_del_catalogo() -> None:
    entities = Path(__file__).parents[3] / "plugins" / "core" / "entities"
    catalog_ids = {t["id"] for f in entities.glob("*.yaml") for t in yaml.safe_load(f.read_text())}
    assert set(TRX_TO_RASTRO.values()) <= catalog_ids
    assert set(RASTRO_TO_TRX) <= catalog_ids
    assert to_trx("rastro.MD5Hash") == ("maltego.Hash", {})
    assert to_trx("rastro.Username") == ("maltego.Alias", {})


def test_tipo_desconocido_pasa_a_frase() -> None:
    assert to_rastro("ejemplo.TipoPropio") == (
        "rastro.Phrase",
        {"trx_type": "ejemplo.TipoPropio"},
    )
    assert to_rastro("maltego.Domain", catalog={"rastro.Phrase"}) == (
        "rastro.Phrase",
        {"trx_type": "maltego.Domain"},
    )
    assert to_rastro("x" * 500)[1]["trx_type"] == "x" * 200


def test_respuesta_correcta() -> None:
    fields = (
        '<Field Name="link#maltego.link.label" DisplayName="L">al revés</Field>'
        '<Field Name="link#maltego.link.color">#f00</Field>'
        '<Field Name="origen" DisplayName="Origen" MatchingRule="strict"> ejemplo </Field>'
        '<Field DisplayName="sin nombre">x</Field>'
    )
    body = response_xml(
        entity_xml("maltego.Phrase", "moc.elpmaxe", fields)
        + entity_xml("maltego.Phrase", "")
        + '<Entity Type="maltego.Domain"><Value>a.example</Value><Weight>x</Weight></Entity>',
        ui("Inform", "hola") + ui("Debug", "detalle") + ui("Inform", "  "),
    )
    got = parse_response(body)
    first, second = got.entities
    assert (first.type, first.value, first.weight) == ("maltego.Phrase", "moc.elpmaxe", 100)
    assert first.link_label == "al revés" and first.fields == {"origen": "ejemplo"}
    assert (second.value, second.weight, second.fields) == ("a.example", None, {})
    assert got.dropped == 1
    assert got.messages == [("Inform", "hola"), ("Debug", "detalle")]


def test_mensaje_de_excepcion() -> None:
    body = (
        b"<MaltegoMessage><MaltegoTransformExceptionMessage><Exceptions>"
        b'<Exception code="1">clave caducada</Exception></Exceptions>'
        b"</MaltegoTransformExceptionMessage></MaltegoMessage>"
    )
    with pytest.raises(TrxServerError, match="clave caducada"):
        parse_response(body)


LAUGHS = (
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
    b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">'
    b'<!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">]>'
    b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
    b'<Entity Type="maltego.Phrase"><Value>&lol3;</Value></Entity>'
    b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
)
EXTERNAL = (
    b'<?xml version="1.0"?><!DOCTYPE m [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
    b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
    b'<Entity Type="maltego.Phrase"><Value>&x;</Value></Entity>'
    b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
)
DTD_ONLY = b'<!DOCTYPE MaltegoMessage SYSTEM "http://198.51.100.1/x.dtd"><MaltegoMessage/>'
DEEP = b"<MaltegoMessage>" + b"<a>" * 1000 + b"</a>" * 1000 + b"</MaltegoMessage>"


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (LAUGHS, "DTD o entidades"),
        (EXTERNAL, "DTD o entidades"),
        (DTD_ONLY, "DTD o entidades"),
        (b" " * (MAX_RESPONSE_BYTES + 1), "pasa de 5 MiB"),
        (DEEP, f"más de {MAX_DEPTH} niveles"),
        (b"<MaltegoMessage><x>\xff\xfe</x></MaltegoMessage>", "mal formado"),
        (b"<html><body>Hola</body></html>", "no es un mensaje TRX"),
        (b"<html><body>Hola<br></body></html>", "mal formado"),
        (b"", "vacía"),
        (b"   \n", "vacía"),
        (b"<MaltegoMessage/>", "falta la respuesta"),
        (b"<MaltegoMessage><x>&#0;</x></MaltegoMessage>", "mal formado"),
        (b'{"entities": []}', "mal formado"),
    ],
)
def test_xml_hostil_se_rechaza(body: bytes, error: str) -> None:
    with pytest.raises(TrxError, match=error):
        parse_response(body)


def test_profundidad_justo_en_el_tope() -> None:
    inner = MAX_DEPTH - 3  # MaltegoMessage > Response > Entities ya son 3 niveles
    body = (
        b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
        + b"<a>" * inner
        + b"</a>" * inner
        + b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
    )
    assert parse_response(body).entities == []
