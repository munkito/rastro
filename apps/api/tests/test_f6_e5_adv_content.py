"""Adversariales F6 · E5: contenido (ficheros, YAML, SVG, manifiesto, identidad). Caja negra."""
# ruff: noqa: E501, RUF001

from typing import Any

import pytest
import yaml

from tests.conftest import Client
from tests.f6_e5_adv_support import (
    SVG,
    entity,
    files,
    ids,
    listing,
    make_zip,
    manifest,
    noise,
    pkg_zip,
    post_zip,
    rejects,
)

pytestmark = pytest.mark.filterwarnings("ignore")

CODE = ("package_file_forbidden", "package_nested_archive", "package_has_code")


def y(obj: Any) -> bytes:
    return yaml.safe_dump(obj).encode()


# ---------- ficheros que no son declarativos ----------


@pytest.mark.parametrize(
    "name",
    ["evil.py", "entities/evil.py", "transforms/t.py", "icons/x.py", "run.sh", "entities/x.sh",
     "icons/x.js", "x.so", "x.pyc", "__pycache__/x.pyc", "entities/x.exe", "entities/x.yaml.py",
     "package.yml", "entities/x.yml", "icons/x.png", "docs/guia.md", "NOTICE", ".env", "../x.py"],
)  # fmt: skip
async def test_ficheros_no_permitidos(admin: Client, name: str) -> None:
    data = make_zip(files() | {name: b"print('hola')\n"})
    body = await rejects(admin, data, 422)
    assert body["detail"] in (*CODE, "zip_path")


@pytest.mark.parametrize(
    "name", ["icons/a.zip", "entities/a.zip", "x.tar.gz", "x.jar", "x.whl", "x.7z"]
)
async def test_archivos_anidados_por_extension(admin: Client, name: str) -> None:
    inner = make_zip(files("dentro"))
    await rejects(admin, make_zip(files() | {name: inner}), 422, *CODE)


@pytest.mark.parametrize("name", ["icons/camuflado.svg", "README.md", "entities/camuflado.yaml"])
async def test_zip_disfrazado_de_otra_extension(admin: Client, name: str) -> None:
    inner = make_zip(files("dentro"))
    r = await post_zip(admin, make_zip(files() | {name: inner}))
    assert r.status_code == 422, (name, r.text[:200])


@pytest.mark.parametrize("key", ["transforms", "formats", "reports"])
async def test_manifiesto_con_codigo_declarado(admin: Client, key: str) -> None:
    man = manifest(**{key: [{"id": "x"}]})
    body = await rejects(admin, pkg_zip(man=man), 422)
    assert body["detail"] in ("package_has_code", "package_manifest")


@pytest.mark.parametrize("key", ["transforms", "formats", "reports"])
async def test_manifiesto_con_codigo_vacio_o_nulo(admin: Client, key: str) -> None:
    r = await post_zip(admin, pkg_zip(man=manifest(**{key: []})))
    assert r.status_code in (201, 422), r.text[:200]


async def test_licencias_y_readme_permitidos(admin: Client) -> None:
    data = make_zip(
        files(
            **{
                "README.md": "# Hola",
                "LICENSE": "MIT",
                "LICENSE.txt": "MIT",
                "LICENSE.md": "MIT",
                "icons__LICENSE-x.txt": "ISC",
            }
        )
    )
    r = await post_zip(admin, data)
    assert r.status_code == 201, r.text[:300]


async def test_readme_no_utf8(admin: Client) -> None:
    for bad in (b"\xff\xfe\x00bad", b"\xc3\x28"):
        r = await post_zip(admin, pkg_zip(README_md=bad))
        assert r.status_code == 422, (bad, r.text[:200])


# ---------- YAML ----------


@pytest.mark.parametrize(
    "text",
    [
        b"a: &x [1,2,3]\nb: *x\n",
        b"- &a {n: 1}\n- *a\n- <<: *a\n",
        b"a: !!python/object/apply:os.system ['id']\n",
        b"a: !!python/name:os.system\n",
        b"a: !!binary aGVsbG8=\n",
        b"\x00a: 1\n",
        b"a: \x00\n",
        b"a: 'sin cerrar\n",
        b"\t- a\n  b: [\n",
    ],
)
async def test_yaml_hostil_en_entities(admin: Client, text: bytes) -> None:
    r = await post_zip(admin, pkg_zip(entities__main_yaml=None, entities__mal_yaml=text))
    assert r.status_code == 422, (text[:30], r.status_code, r.text[:200])
    assert r.json()["detail"] in ("package_yaml", "package_invalid", "package_text")
    assert "acme" not in ids(await listing(admin))


async def test_yaml_alias_en_el_manifiesto(admin: Client) -> None:
    text = b"id: acme\nversion: 1.0.0\ncontract: 1\nname: &n X\nauthor: *n\nlicense: MIT\n"
    await rejects(admin, pkg_zip(package_yaml=text), 422, "package_yaml", "package_manifest")


async def test_yaml_bomba_de_alias(admin: Client) -> None:
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]" for i in range(1, 9)]
    await rejects(admin, pkg_zip(entities__bomba_yaml="\n".join(lines) + "\n"), 422, "package_yaml")


async def test_yaml_muy_anidado(admin: Client) -> None:
    deep = b"[" * 50_000 + b"]" * 50_000
    r = await post_zip(admin, pkg_zip(entities__hondo_yaml=deep))
    assert r.status_code == 422, r.status_code


async def test_yaml_de_mas_de_1_mib(admin: Client) -> None:
    big = y([entity("acme")]) + b"# " + noise(1024 * 1024) + b"\n"
    await rejects(admin, pkg_zip(entities__main_yaml=big), 422, "package_yaml")


async def test_yaml_cadena_enorme_en_un_campo(admin: Client) -> None:
    ent = entity("acme", display_name="N" * 900_000)
    r = await post_zip(admin, pkg_zip(entities__main_yaml=y([ent])))
    assert r.status_code in (201, 422), r.status_code
    assert r.status_code != 500


async def test_yaml_utf16_y_bom(admin: Client) -> None:
    text = y([entity("acme")])
    r16 = await post_zip(
        admin,
        pkg_zip(entities__main_yaml="﻿".encode("utf-16-le") + text.decode().encode("utf-16-le")),
    )
    assert r16.status_code == 422 and r16.json()["detail"] == "package_yaml", r16.text[:200]
    bom = await post_zip(
        admin, pkg_zip("bom", entities__main_yaml=b"\xef\xbb\xbf" + y([entity("bom")]))
    )
    assert bom.status_code in (201, 422), bom.text[:200]


async def test_manifiesto_campos_invalidos(admin: Client) -> None:
    bad: list[dict[str, Any]] = [
        manifest(version="uno"), manifest(contract=0), manifest(contract="1"), manifest(contract=True),
        manifest(name=""), manifest(name="n" * 129), manifest(extra="x"), manifest(depends="x"),
        manifest(license=None),
    ]  # fmt: skip
    for man in bad:
        r = await post_zip(admin, pkg_zip(man=man))
        assert r.status_code == 422, (man, r.status_code, r.text[:200])
    assert "acme" not in ids(await listing(admin))


async def test_manifiesto_no_es_un_mapa(admin: Client) -> None:
    for text in (b"- a\n- b\n", b"hola\n", b"", b"null\n", b"123\n"):
        r = await post_zip(admin, pkg_zip(package_yaml=text))
        assert r.status_code == 422, (text, r.text[:200])


async def test_sin_manifiesto_ni_tipos(admin: Client) -> None:
    assert (await post_zip(admin, pkg_zip(package_yaml=None))).status_code == 422
    r = await post_zip(admin, pkg_zip("sintipos", entities__main_yaml=None, icons__widget_svg=None))
    assert r.status_code in (201, 422), r.text[:200]


# ---------- SVG ----------

XMLNS = 'xmlns="http://www.w3.org/2000/svg"'


@pytest.mark.parametrize(
    "svg",
    [
        f"<svg {XMLNS}><script>alert(1)</script></svg>",
        f'<svg {XMLNS} onload="alert(1)"><circle r="1"/></svg>',
        f'<svg {XMLNS}><circle r="1" onclick="x()"/></svg>',
        f'<svg {XMLNS} xmlns:xlink="http://www.w3.org/1999/xlink"><a xlink:href="javascript:alert(1)"><circle r="1"/></a></svg>',
        f'<svg {XMLNS}><a href="https://evil.example/x"><circle r="1"/></a></svg>',
        f'<svg {XMLNS}><image href="http://evil.example/p.png"/></svg>',
        f'<svg {XMLNS}><circle r="1" style="fill:url(http://evil.example/x)"/></svg>',
        f'<svg {XMLNS}><circle r="1" fill="url(//evil.example/x)"/></svg>',
        f"<svg {XMLNS}><style>@import url(http://evil.example/a.css);</style></svg>",
        f'<svg {XMLNS}><style>@import "x.css";</style></svg>',
        f'<?xml-stylesheet href="http://evil.example/s.css"?><svg {XMLNS}/>',
        f"<svg {XMLNS}><foreignObject><div>x</div></foreignObject></svg>",
        f"<svg {XMLNS}><FOREIGNOBJECT/></svg>",
        f"<svg {XMLNS}><ScRiPt>1</ScRiPt></svg>",
        f'<svg {XMLNS} ONLOAD="x()"/>',
        f'<!DOCTYPE svg [<!ENTITY a "x">]><svg {XMLNS}>&a;</svg>',
        f'<!DOCTYPE svg SYSTEM "http://evil.example/x.dtd"><svg {XMLNS}/>',
        f"<svg {XMLNS}>\x00</svg>",
        f'<svg {XMLNS}><circle r="1"',
        "no es un svg",
        "",
    ],
)
async def test_svg_hostil(admin: Client, svg: str) -> None:
    r = await post_zip(admin, pkg_zip(icons__widget_svg=svg.encode()))
    assert r.status_code == 422, (svg[:60], r.status_code, r.text[:200])
    assert r.json()["detail"] in ("package_svg", "package_text")
    assert "acme" not in ids(await listing(admin))


async def test_svg_utf16_y_demasiado_grande(admin: Client) -> None:
    r = await post_zip(admin, pkg_zip(icons__widget_svg=SVG.encode("utf-16")))
    assert r.status_code == 422 and r.json()["detail"] == "package_svg", r.text[:200]
    pad = f'<svg {XMLNS}><!--{noise(32_768).decode()}--><circle r="1"/></svg>'.encode()
    assert len(pad) > 32 * 1024
    r2 = await post_zip(admin, pkg_zip(icons__widget_svg=pad))
    assert r2.status_code == 422 and r2.json()["detail"] == "package_svg"


async def test_svg_limpio_con_url_interna_o_data_si_vale(admin: Client) -> None:
    svg = (
        f'<svg {XMLNS}><defs><linearGradient id="g"><stop offset="0"/></linearGradient></defs>'
        '<circle r="9" fill="url(#g)"/></svg>'
    )
    r = await post_zip(admin, pkg_zip(icons__widget_svg=svg.encode()))
    assert r.status_code == 201, r.text[:300]


# ---------- identidad y espacio de nombres ----------


@pytest.mark.parametrize("pid", ["core", "rastro", "remote", "import", "transform", "maltego"])
async def test_ids_reservados(admin: Client, pid: str) -> None:
    await rejects(admin, pkg_zip(pid), 409, "package_id_reserved")


@pytest.mark.parametrize(
    "pid", ["Core", "CORE", "Rastro", "RASTRO", "Maltego", "rastro ", " core", "core\n"]
)
async def test_ids_reservados_con_variantes(admin: Client, pid: str) -> None:
    man = manifest(pid)
    ent = [entity("acme")]
    data = make_zip(files(man=man, entities__main_yaml=y(ent)))
    r = await post_zip(admin, data)
    assert r.status_code in (409, 422), (pid, r.status_code)
    assert pid not in ids(await listing(admin))


@pytest.mark.parametrize(
    "pid", ["a.b", "ácme", "acme-x", "1acme", "", "a" * 33, "A", "a b", "../x", "ａｃｍｅ"]
)
async def test_ids_con_forma_invalida(admin: Client, pid: str) -> None:
    man = manifest(pid)
    data = make_zip(files(man=man, entities__main_yaml=y([entity("acme")])))
    r = await post_zip(admin, data)
    assert r.status_code == 422, (pid, r.status_code, r.text[:200])


async def test_id_de_32_caracteres_vale_y_se_repite_409(admin: Client) -> None:
    pid = "p" + "a" * 31
    assert (await post_zip(admin, pkg_zip(pid))).status_code == 201
    await rejects(admin, pkg_zip(pid), 409, "package_exists")


@pytest.mark.parametrize(
    "tid",
    [
        "otro.Widget",
        "rastro.Evil",
        "acmex.Widget",
        "Acme.Widget",
        "acme",
        "acme.",
        "acme..X",
        "acme.A.B",
        "core.Widget",
    ],
)
async def test_tipos_fuera_del_espacio_de_nombres(admin: Client, tid: str) -> None:
    ent = entity("acme") | {"id": tid}
    r = await post_zip(admin, pkg_zip(entities__main_yaml=y([ent])))
    assert r.status_code == 422, (tid, r.status_code, r.text[:200])
    assert "acme" not in ids(await listing(admin))
    if "." in tid and tid.split(".")[0] != "acme" and tid.count(".") == 1 and tid.split(".")[1]:
        assert r.json()["detail"] == "type_namespace"


async def test_un_tipo_ajeno_entre_los_buenos_rechaza_todo(admin: Client) -> None:
    ents = [entity("acme"), entity("acme", "Otro") | {"id": "rastro.Intruso"}]
    body = await rejects(admin, pkg_zip(entities__main_yaml=y(ents)), 422, "type_namespace")
    assert "rastro.Intruso" in str(body.get("types"))


async def test_tipo_con_espacio_de_otro_paquete_instalado(admin: Client) -> None:
    assert (await post_zip(admin, pkg_zip("uno"))).status_code == 201
    ent = entity("dos") | {"id": "uno.Colado"}
    await rejects(admin, pkg_zip("dos", entities__main_yaml=y([ent])), 422, "type_namespace")


async def test_tipo_repetido_dentro_del_paquete_y_entre_ficheros(admin: Client) -> None:
    r = await post_zip(admin, pkg_zip(entities__main_yaml=y([entity("acme"), entity("acme")])))
    assert r.status_code == 422 and r.json()["detail"] in ("package_invalid", "package_yaml"), (
        r.text[:200]
    )
    r = await post_zip(admin, pkg_zip(entities__otra_yaml=y([entity("acme")])))
    assert r.status_code == 422, r.text[:200]


async def test_tipo_invalido_contra_el_catalogo(admin: Client) -> None:
    cases = [
        entity("acme", base="rastro.NoExiste"),
        entity("acme", icon="icons/falta.svg"),
        entity("acme", icon="../x.svg"),
        entity("acme", base="acme.Widget"),
        entity("acme", value_property="no_esta"),
    ]
    for ent in cases:
        r = await post_zip(admin, pkg_zip(entities__main_yaml=y([ent])))
        assert r.status_code == 422, (ent, r.status_code, r.text[:200])
    assert "acme" not in ids(await listing(admin))


async def test_prioridad_de_deteccion_repetida_con_el_catalogo(admin: Client) -> None:
    det = {"detect": {"priority": 10, "regex": "^zz$"}}
    a = entity("acme") | det
    b = entity("acme", "Dos") | det
    r = await post_zip(admin, pkg_zip(entities__main_yaml=y([a, b])))
    assert r.status_code in (201, 422), r.text[:200]  # sin docs del campo exacto: no 5xx
