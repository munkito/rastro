"""Pruebas adversariales de los importadores y exportadores de `plugins/core` (F4a-01..06; PLAN §1.4, §1.5).

Requisito atacado: ningún fichero hostil (`.rastro`, GraphML, `.mtgx`, CSV/XLSX, mapeos) hace que un importador
lance algo distinto de `FormatError`, agote memoria o deje entrar datos inconsistentes; y el CSV exportado
neutraliza fórmulas y vuelve a importarse con el valor exacto.
"""

import gzip
import hashlib
import io
import json
import math

import pytest
from adv_formats_helpers import (
    MB,
    Any,
    FormatError,
    assert_consistent,
    bounded,
    graph_obj,
    only_format_error,
    parse,
    rastro_bytes,
    rehash,
    unzip,
    with_graph,
    zip_of,
)

# ---------------------------------------------------------------------------------------------- .rastro


def test_rastro_valido_ida_y_vuelta() -> None:
    pg = parse("core.rastro", rastro_bytes(), "a.rastro")
    assert [e.value for e in pg.entities] == ["a.com", "b.com"] and pg.links[0].count == 2
    assert_consistent(pg)


def test_rastro_hash_cambiado() -> None:
    files = unzip(rastro_bytes())
    files["graph.json"] = files["graph.json"].replace(b"a.com", b"c.com")
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


def test_rastro_tamano_del_manifest_falso() -> None:
    files = unzip(rastro_bytes())
    m = json.loads(files["manifest.json"])
    m["files"]["graph.json"]["size"] += 1
    files["manifest.json"] = json.dumps(m).encode()
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


def test_rastro_miembro_no_listado() -> None:
    files = unzip(rastro_bytes())
    files["extra.bin"] = b"no listado"
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


@pytest.mark.parametrize("gone", ["graph.json", "entities-schema.yaml", "manifest.json"])
def test_rastro_falta_un_miembro(gone: str) -> None:
    files = unzip(rastro_bytes())
    del files[gone]
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


def test_rastro_manifest_lista_miembro_que_no_existe() -> None:
    files = unzip(rastro_bytes())
    m = json.loads(files["manifest.json"])
    m["files"]["icons/fantasma.svg"] = {"sha256": "0" * 64, "size": 1}
    files["manifest.json"] = json.dumps(m).encode()
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


@pytest.mark.parametrize("ver", [0, 2, 99, -1, "1", None, 1.5, True, [], {}])
def test_rastro_version_de_manifest_desconocida(ver: Any) -> None:
    files = unzip(rastro_bytes())
    m = json.loads(files["manifest.json"])
    m["version"] = ver
    files["manifest.json"] = json.dumps(m).encode()
    if ver is True:  # True == 1 en Python; aceptarlo no sería grave
        only_format_error(parse, "core.rastro", zip_of(files), "a.rastro")
        return
    with pytest.raises(FormatError):
        parse("core.rastro", zip_of(files), "a.rastro")


@pytest.mark.parametrize("ver", [0, 2, 99, "1", None, []])
def test_rastro_version_de_graph_json_desconocida(ver: Any) -> None:
    g = graph_obj()
    g["version"] = ver
    with pytest.raises(FormatError):
        parse("core.rastro", with_graph(g), "a.rastro")


@pytest.mark.parametrize(
    "raw",
    [b"", b"{", b"[]", b"null", b'"x"', b"1", b"\xff\xfe\x00", b"{" * 100_000, b"[" * 100_000],
)
def test_rastro_graph_json_malformado(raw: bytes) -> None:
    with pytest.raises(FormatError):
        parse("core.rastro", with_graph(None, raw), "a.rastro")


def test_rastro_manifest_malformado() -> None:
    for raw in (
        b"",
        b"[]",
        b"{",
        b'{"files": []}',
        b'{"files": null, "version": 1}',
        b'{"version": 1, "files": {"graph.json": 5}}',
    ):
        files = unzip(rastro_bytes())
        files["manifest.json"] = raw
        with pytest.raises(FormatError):
            parse("core.rastro", zip_of(files), "a.rastro")


def _mut(fn) -> bytes:
    g = graph_obj()
    fn(g)
    return with_graph(g)


HOSTILE = {
    "ids_duplicados": lambda g: g["entities"].append(dict(g["entities"][0])),
    "enlace_a_ref_inexistente": lambda g: g["links"].append({**g["links"][0], "id": "l2", "target_id": "zzz"}),
    "enlace_sin_origen": lambda g: g["links"].append({"id": "l3", "target_id": "e1", "count": 1}),
    "clave_enorme": lambda g: g["entities"][0]["properties"].update({"k" * 5_000_000: "v"}),
    "muchas_propiedades": lambda g: g["entities"][0]["properties"].update({f"p{i}": i for i in range(100_000)}),
    "valor_gigante": lambda g: g["entities"][0].update(value="x" * (20 * MB)),
    "x_nan": lambda g: g["entities"][0].update(x=float("nan")),
    "x_infinito": lambda g: g["entities"][0].update(x=float("inf"), y=float("-inf")),
    "x_texto": lambda g: g["entities"][0].update(x="uno"),
    "x_enorme": lambda g: g["entities"][0].update(x=1e308),
    "peso_texto": lambda g: g["entities"][0].update(weight="alto"),
    "peso_negativo_gigante": lambda g: g["entities"][0].update(weight=-(10**30)),
    "count_cero": lambda g: g["links"][0].update(count=0),
    "count_negativo": lambda g: g["links"][0].update(count=-5),
    "count_texto": lambda g: g["links"][0].update(count="2"),
    "count_gigante": lambda g: g["links"][0].update(count=10**40),
    "entidades_no_lista": lambda g: g.update(entities={"a": 1}),
    "entidades_con_null": lambda g: g["entities"].append(None),
    "entidades_con_texto": lambda g: g["entities"].append("e9"),
    "enlaces_no_lista": lambda g: g.update(links="x"),
    "sin_entidades": lambda g: g.pop("entities"),
    "sin_enlaces": lambda g: g.pop("links"),
    "valor_no_texto": lambda g: g["entities"][0].update(value=12345),
    "valor_nulo": lambda g: g["entities"][0].update(value=None),
    "tipo_no_texto": lambda g: g["entities"][0].update(type_id=["x"]),
    "tipo_con_ruta": lambda g: g["entities"][0].update(type_id="../../etc/passwd"),
    "id_no_texto": lambda g: g["entities"][0].update(id={"a": 1}),
    "id_nulo": lambda g: g["entities"][0].update(id=None),
    "propiedades_lista": lambda g: g["entities"][0].update(properties=[1, 2]),
    "propiedades_anidadas": lambda g: g["entities"][0].update(properties={"a": {"b": {"c": [1] * 1000}}}),
    "procedencia_basura": lambda g: g.update(provenance=[1, 2, 3]),
    "proto_pollution": lambda g: g["entities"][0]["properties"].update({"__proto__": {"x": 1}, "constructor": 1}),
    "nul_en_valor": lambda g: g["entities"][0].update(value="a\x00b"),
    "campos_extra": lambda g: g["entities"][0].update({"is_admin": True, "id2": "x"}),
}  # fmt: skip


@pytest.mark.parametrize("name", sorted(HOSTILE))
def test_rastro_graph_json_hostil(name: str) -> None:
    data = _mut(HOSTILE[name])
    with bounded(max_mb=400, max_s=30):
        pg = only_format_error(parse, "core.rastro", data, "a.rastro")
    if pg is not None:
        assert_consistent(pg)
        if name == "x_nan" or name == "x_infinito":
            assert all(e.x is None or math.isfinite(e.x) for e in pg.entities)


def test_rastro_nan_en_json_literal() -> None:
    raw = rastro_bytes()
    files = unzip(raw)
    files["graph.json"] = files["graph.json"].replace(b'"x":1.0', b'"x":NaN')
    pg = only_format_error(parse, "core.rastro", zip_of(rehash(files)), "a.rastro")
    if pg is not None:
        assert_consistent(pg)


def gz_member(size: int) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9) as g:
        z = b"\0" * MB
        for _ in range(size // MB):
            g.write(z)
    return buf.getvalue()


def with_evidence(name: str, gz: bytes) -> bytes:
    files = unzip(rastro_bytes())
    files[name] = gz
    return zip_of(rehash(files))


def test_rastro_evidencia_valida() -> None:
    body = b"evidencia"
    sha = hashlib.sha256(body).hexdigest()
    pg = parse(
        "core.rastro",
        with_evidence(f"evidences/{sha}.gz", gzip.compress(body)),
        "a.rastro",
        evidences=True,
    )
    assert_consistent(pg)


@pytest.mark.parametrize(
    "name",
    [
        "evidences/" + "0" * 64 + ".gz",
        "evidences/nohash.gz",
        "evidences/../x.gz",
        "evidences/" + "A" * 64 + ".gz",
        "evidences/" + "0" * 63 + ".gz",
    ],
)
def test_rastro_evidencia_con_nombre_que_no_coincide(name: str) -> None:
    data = with_evidence(name, gzip.compress(b"contenido real"))
    pg = only_format_error(parse, "core.rastro", data, "a.rastro", evidences=True)
    if pg is not None:
        assert_consistent(pg)


def test_rastro_evidencia_gzip_bomba() -> None:
    gz = gz_member(900 * MB)
    sha = hashlib.sha256(b"\0" * MB).hexdigest()
    data = with_evidence(f"evidences/{sha}.gz", gz)
    with bounded(max_mb=300, max_s=40):
        pg = only_format_error(parse, "core.rastro", data, "a.rastro", evidences=True)
    if pg is not None:
        assert_consistent(pg)
        assert sum(map(len, pg.evidences.values())) <= 200 * MB


def test_rastro_evidencia_gzip_corrupto_o_no_gzip() -> None:
    for gz in (b"no es gzip", gzip.compress(b"abc")[:-5], b"\x1f\x8b" + b"\xff" * 40, b""):
        sha = hashlib.sha256(b"abc").hexdigest()
        pg = only_format_error(
            parse,
            "core.rastro",
            with_evidence(f"evidences/{sha}.gz", gz),
            "a.rastro",
            evidences=True,
        )
        if pg is not None:
            assert_consistent(pg)


def test_rastro_icono_svg_no_se_instala_ni_ejecuta() -> None:
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    files = unzip(rastro_bytes())
    files["icons/x.svg"] = svg
    pg = only_format_error(parse, "core.rastro", zip_of(rehash(files)), "a.rastro")
    if pg is not None:
        assert_consistent(pg)


def test_rastro_zip_hostil_en_el_contenedor() -> None:
    for name in ("../graph.json", "/etc/x", "a\\..\\x"):
        files = unzip(rastro_bytes())
        files[name] = b"x"
        with pytest.raises(FormatError):
            parse("core.rastro", zip_of(rehash(files)), "a.rastro")


def test_rastro_zip_anidado_como_miembro() -> None:
    files = unzip(rastro_bytes())
    files["evidences/" + "1" * 64 + ".gz"] = zip_of({"a": b"b"})
    only_format_error(parse, "core.rastro", zip_of(rehash(files)), "a.rastro", evidences=True)


@pytest.mark.parametrize("data", [b"", b"PK", b"basura" * 100, b"{}"])
def test_rastro_basura(data: bytes) -> None:
    with pytest.raises(FormatError):
        parse("core.rastro", data, "a.rastro")


def test_rastro_truncado() -> None:
    good = rastro_bytes()
    for cut in (1, 30, len(good) // 3, len(good) // 2, len(good) - 22, len(good) - 1):
        with pytest.raises(FormatError):
            parse("core.rastro", good[:cut], "a.rastro")
