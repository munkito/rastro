"""Formato .rastro: ficheros manipulados, dañados o hostiles."""

import gzip
import hashlib
import json

import pytest
from fmt_helpers import exporter, importer, make_zip, read_zip, sample_graph, src

from rastro_sdk.safe_io import FormatError

W = exporter("core.rastro").write
P = importer("core.rastro").parse


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def rebuilt(files: dict[str, bytes], *, fix_manifest: bool = True) -> bytes:
    """Un .rastro con `files` y, si se pide, el manifiesto recalculado."""
    files = {k: v for k, v in files.items() if k != "manifest.json"}
    if fix_manifest:
        manifest = {
            "format": "rastro",
            "version": 1,
            "meta": {},
            "files": {n: {"sha256": sha(b), "size": len(b)} for n, b in files.items()},
        }
        files["manifest.json"] = json.dumps(manifest).encode()
    return make_zip(dict(files))  # type: ignore[arg-type]


def code_of(data: bytes) -> str:
    with pytest.raises(FormatError) as exc:
        P(src(data, "x.rastro"))
    return exc.value.code


def test_hash_cambiado() -> None:
    files = read_zip(W(sample_graph()))
    manifest = json.loads(files["manifest.json"])
    manifest["files"]["graph.json"]["sha256"] = "0" * 64
    files["manifest.json"] = json.dumps(manifest).encode()
    assert code_of(make_zip(dict(files))) == "hash_mismatch"  # type: ignore[arg-type]


def test_contenido_alterado_sin_tocar_el_manifiesto() -> None:
    files = read_zip(W(sample_graph()))
    files["graph.json"] = files["graph.json"].replace(b"Mi grafo", b"Otro")
    assert code_of(make_zip(dict(files))) == "hash_mismatch"  # type: ignore[arg-type]


def test_miembro_sin_listar() -> None:
    files = read_zip(W(sample_graph()))
    files["extra.txt"] = b"x"
    assert code_of(make_zip(dict(files))) == "unlisted_member"  # type: ignore[arg-type]


def test_miembro_listado_que_falta() -> None:
    files = read_zip(W(sample_graph()))
    del files["entities-schema.yaml"]
    assert code_of(make_zip(dict(files))) == "missing_member"  # type: ignore[arg-type]


def test_sin_manifiesto() -> None:
    files = read_zip(W(sample_graph()))
    del files["manifest.json"]
    assert code_of(make_zip(dict(files))) == "manifest_missing"  # type: ignore[arg-type]


@pytest.mark.parametrize("version", [2, 0, "1", None])
def test_version_no_soportada(version: object) -> None:
    files = read_zip(W(sample_graph()))
    manifest = json.loads(files["manifest.json"])
    manifest["version"] = version
    files["manifest.json"] = json.dumps(manifest).encode()
    assert code_of(make_zip(dict(files))) == "unsupported_version"  # type: ignore[arg-type]


def test_version_del_grafo_no_soportada() -> None:
    files = read_zip(W(sample_graph()))
    graph = json.loads(files["graph.json"])
    graph["version"] = 9
    files["graph.json"] = json.dumps(graph).encode()
    assert code_of(rebuilt(files)) == "unsupported_version"


def test_evidencia_con_hash_que_no_cuadra() -> None:
    files = read_zip(W(sample_graph(evidences=True)))
    name = next(n for n in files if n.startswith("evidences/"))
    files[name] = gzip.compress(b"otro contenido")
    assert code_of(rebuilt(files)) == "hash_mismatch"


def test_evidencia_bomba_de_gzip() -> None:
    files = read_zip(W(sample_graph()))
    body = gzip.compress(b"\0" * (300 * 1024 * 1024), 9)
    files[f"evidences/{sha(b'x')}.gz"] = body
    assert code_of(rebuilt(files)) == "zip_bomb"


def test_evidencia_gzip_roto() -> None:
    files = read_zip(W(sample_graph()))
    files[f"evidences/{sha(b'x')}.gz"] = b"no es gzip"
    assert code_of(rebuilt(files)) == "gzip_invalid"
    files[f"evidences/{sha(b'x')}.gz"] = gzip.compress(b"x" * 1000)[:-12]
    assert code_of(rebuilt(files)) == "gzip_invalid"


def test_ruta_con_salto_de_carpeta() -> None:
    assert code_of(make_zip({"../x": b"1", "manifest.json": b"{}"})) == "zip_path"


def test_no_es_un_zip() -> None:
    assert code_of(b"hola") == "zip_invalid"


def test_json_roto() -> None:
    files = read_zip(W(sample_graph()))
    files["graph.json"] = b"{no es json"
    assert code_of(rebuilt(files)) == "json_invalid"


def test_entidades_malformadas_se_saltan() -> None:
    files = read_zip(W(sample_graph()))
    graph = json.loads(files["graph.json"])
    graph["entities"] += [
        {"id": "z"},
        "texto",
        {"id": "e1", "type_id": "rastro.Phrase", "value": "d"},
    ]
    files["graph.json"] = json.dumps(graph).encode()
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert len(parsed.entities) == 3 and len(parsed.skipped) == 3


def test_schema_que_no_es_una_lista_da_aviso() -> None:
    files = read_zip(W(sample_graph()))
    files["entities-schema.yaml"] = b"a: 1\n"
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert parsed.types_schema == [] and any("entities-schema" in w for w in parsed.warnings)
    files["entities-schema.yaml"] = b"!!python/object/apply:os.system ['id']\n"
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert parsed.types_schema == [] and any("entities-schema" in w for w in parsed.warnings)


def test_procedencia_inexistente_da_aviso() -> None:
    files = read_zip(W(sample_graph()))
    graph = json.loads(files["graph.json"])
    graph["entities"][0]["provenance"].append("fantasma")
    files["graph.json"] = json.dumps(graph).encode()
    parsed = P(src(rebuilt(files), "x.rastro"))
    assert len(parsed.entities[0].provenance) == 2
    assert any("procedencia" in w.lower() for w in parsed.warnings)
