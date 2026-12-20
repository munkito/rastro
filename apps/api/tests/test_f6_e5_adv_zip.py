"""Adversariales F6 · E5: estructura del zip y topes (F6-20). Caja negra, desde REQUIREMENTS y api/F6 §6."""
# ruff: noqa: E501, RUF001, RUF005

import io
import random
import struct
import zipfile
from typing import Any

import pytest
import yaml

from rastro_api.settings import get_settings
from tests.conftest import Client
from tests.f6_e5_adv_support import (
    MIB,
    SVG,
    entity,
    files,
    ids,
    listing,
    make_zip,
    pkg_zip,
    post_zip,
    raw_zip_entry,
    rejects,
)

pytestmark = pytest.mark.filterwarnings("ignore")

PATH_CODES = ("zip_path", "package_file_forbidden")


async def test_instalacion_basica_y_una_carpeta_envoltorio(admin: Client) -> None:
    assert (await post_zip(admin, pkg_zip("raiz"))).status_code == 201
    wrapped = make_zip(files("envuelto"), prefix="envuelto-1.0.0/")
    r = await post_zip(admin, wrapped)
    assert r.status_code == 201, r.text
    assert {"raiz", "envuelto"} <= ids(await listing(admin))


@pytest.mark.parametrize(
    "name",
    ["../evil.yaml", "entities/../../evil.yaml", "/etc/evil.yaml", "entities\\..\\evil.yaml",
     "C:/evil.yaml", "C:\\evil.yaml", "entities/./../x.yaml", "//host/share/x.yaml"],
)  # fmt: skip
async def test_rutas_que_salen_o_son_de_windows(admin: Client, name: str) -> None:
    data = make_zip(files() | {name: b"x: 1\n"})
    await rejects(admin, data, 422, *PATH_CODES)


@pytest.mark.parametrize(
    "name",
    ["．．/evil.yaml", "entities/．．/x.yaml", "entities/ｘ.yaml", "entities/\u202eyaml.exe",
     "entities/a\x00.yaml", "entities/é.yaml", "entities/e\u0301.yaml"],
)  # fmt: skip
async def test_nombres_unicode_raros_no_se_cuelan(admin: Client, name: str) -> None:
    """Fuera de la lista blanca: 422 y no queda nada instalado (nunca 5xx)."""
    data = make_zip(files() | {name: b"x: 1\n"})
    r = await post_zip(admin, data)
    assert r.status_code == 422, (name, r.status_code, r.text[:300])
    assert "acme" not in ids(await listing(admin))


async def test_nombre_con_nul_en_bruto(admin: Client) -> None:
    data = raw_zip_entry(b"package.yaml\x00.py", b"id: acme\n")
    r = await post_zip(admin, data)
    assert r.status_code == 422, r.text


async def test_nombre_no_utf8(admin: Client) -> None:
    data = raw_zip_entry(b"entities/\xff\xfe.yaml", b"[]\n", flag=0x800)
    r = await post_zip(admin, data)
    assert r.status_code == 422
    assert r.json()["detail"] in ("package_name_encoding", "zip_invalid", "zip_path")


async def test_colision_por_mayusculas_no_instala_dos_iconos(admin: Client) -> None:
    data = make_zip(files() | {"icons/Widget.svg": SVG.encode()})
    r = await post_zip(admin, data)
    assert r.status_code < 500, r.text
    if r.status_code == 201:  # si lo acepta, el icono del tipo debe seguir siendo el suyo
        assert (await admin.get("/api/catalog/icons/acme.Widget.svg")).status_code == 200


async def test_entradas_repetidas(admin: Client) -> None:
    members = list(files().items()) + [("icons/widget.svg", SVG.replace("9", "8").encode())]
    await rejects(admin, make_zip(members), 422, "zip_duplicate")


async def test_repetida_con_distinta_ruta_equivalente(admin: Client) -> None:
    members = list(files().items()) + [("icons//widget.svg", SVG.encode())]
    r = await post_zip(admin, make_zip(members))
    assert r.status_code in (201, 422), r.text
    if r.status_code == 422:
        assert r.json()["detail"] in ("zip_duplicate", "zip_path", "package_file_forbidden")


async def test_enlace_simbolico(admin: Client) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files().items():
            z.writestr(k, v)
        info = zipfile.ZipInfo("icons/link.svg")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        z.writestr(info, "/etc/passwd")
    await rejects(admin, buf.getvalue(), 422, "zip_link")


async def test_entrada_directorio_con_nombre_de_fichero(admin: Client) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files().items():
            z.writestr(k, v)
        info = zipfile.ZipInfo("entities/trampa.yaml/")
        info.external_attr = (0o40755 << 16) | 0x10
        z.writestr(info, b"")
    r = await post_zip(admin, buf.getvalue())
    assert r.status_code < 500, r.text


async def test_cifrado_bit_de_cifrado(admin: Client) -> None:
    data = raw_zip_entry(b"package.yaml", b"id: acme\n", flag=0x1)
    await rejects(admin, data, 422, "zip_encrypted")


async def test_zip_vacio_y_basura(admin: Client) -> None:
    empty = make_zip({})
    assert (await post_zip(admin, empty)).status_code == 422
    for junk in (b"", b"PK", b"PK\x05\x06" + b"\x00" * 18, b"\x00" * 1000, b"not a zip" * 100):
        r = await post_zip(admin, junk)
        assert r.status_code in (413, 422) and r.status_code < 500, (junk[:8], r.text[:200])


async def test_zip64_forzado_no_rompe(admin: Client) -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files().items():
            with z.open(k, "w", force_zip64=True) as f:
                f.write(v)
    r = await post_zip(admin, buf.getvalue())
    assert r.status_code in (201, 422), r.text


async def test_data_descriptor_legitimo_se_instala(admin: Client) -> None:
    class Sink(io.RawIOBase):  # no se puede buscar: zipfile usa data descriptors
        def __init__(self) -> None:
            self.b = bytearray()

        def writable(self) -> bool:
            return True

        def write(self, d: Any) -> int:
            self.b += bytes(d)
            return len(d)

    sink = Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as z:  # type: ignore[arg-type]
        for k, v in files().items():
            z.writestr(k, v)
    r = await post_zip(admin, bytes(sink.b))
    assert r.status_code == 201, r.text


async def test_directorio_central_miente_sobre_el_tamano(admin: Client) -> None:
    """Declara 100 bytes y trae 30 MiB de ceros: no puede esquivar el tope de descomprimidos."""
    comment = b"# " + b"a" * (30 * MIB) + b"\n"
    data = bytearray(make_zip(files() | {"entities/extra.yaml": comment}))
    idx = data.rfind(b"PK\x01\x02")
    while idx != -1:
        name_len = struct.unpack_from("<H", data, idx + 28)[0]
        if bytes(data[idx + 46 : idx + 46 + name_len]) == b"entities/extra.yaml":
            struct.pack_into("<I", data, idx + 24, 100)  # tamaño sin comprimir declarado
            break
        idx = data.rfind(b"PK\x01\x02", 0, idx)
    r = await post_zip(admin, bytes(data))
    assert r.status_code in (413, 422), r.text[:300]
    assert "acme" not in ids(await listing(admin))


async def test_comentario_de_64_kib_y_basura_delante(admin: Client) -> None:
    base = make_zip(files("coment"))
    buf = io.BytesIO(base)
    with zipfile.ZipFile(buf, "a") as z:
        z.comment = b"c" * 65535
    r = await post_zip(admin, buf.getvalue())
    assert r.status_code < 500, r.text
    poly = b"#!/bin/sh\nrm -rf /\n" + make_zip(files("poli"))
    r2 = await post_zip(admin, poly)
    assert r2.status_code < 500, r2.text
    if r2.status_code == 201:
        import hashlib

        assert r2.json()["sha256"] == hashlib.sha256(poly).hexdigest()


async def test_dos_carpetas_raiz_o_carpeta_y_raiz(admin: Client) -> None:
    a = make_zip(files("dos"), prefix="a/")
    b = make_zip({"b/" + k: v for k, v in files("dos").items()})
    mixed = zipfile.ZipFile(io.BytesIO(a))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n in mixed.namelist():
            z.writestr(n, mixed.read(n))
        z.writestr("b/README.md", "otra carpeta")
    await rejects(admin, buf.getvalue(), 422)
    assert b  # el zip con solo "b/" sí es válido (una sola carpeta)
    assert (await post_zip(admin, b)).status_code == 201


async def test_carpeta_envoltorio_anidada_dos_niveles(admin: Client) -> None:
    await rejects(admin, make_zip(files("niv"), prefix="a/b/"), 422)


async def test_manifiesto_en_raiz_y_en_carpeta_a_la_vez(admin: Client) -> None:
    members = list(files("dob").items()) + [("sub/package.yaml", files("dob")["package.yaml"])]
    await rejects(admin, make_zip(members), 422)


def _padded(pad: int) -> bytes:
    """Zip sin comprimir (STORED) con un README.md de `pad` bytes imprimibles."""
    rnd = random.Random(7)  # noqa: S311
    text = bytes(rnd.choice(b"abcdefghij \n") for _ in range(pad))
    return make_zip(files("tope") | {"README.md": text}, compress=zipfile.ZIP_STORED)


async def test_tope_de_5_mib_del_zip_mas_menos_uno(admin: Client) -> None:
    limit = get_settings().package_max_bytes
    assert limit == 5 * MIB
    base = len(_padded(0))
    at = _padded(limit - base)
    assert len(at) == limit
    over = _padded(limit - base + 1)
    assert len(over) == limit + 1
    r = await post_zip(admin, over)
    assert r.status_code == 413 and r.json()["detail"] == "package_too_large", r.text[:200]
    assert "tope" not in ids(await listing(admin))
    r = await post_zip(admin, at)
    # exactamente el tope no es "demasiado grande"; puede fallar por otra razón (README gigante), no por tamaño
    assert not (r.status_code == 413 and r.json().get("detail") == "package_too_large"), r.text[
        :200
    ]


async def test_cuerpo_enorme_se_corta(admin: Client) -> None:
    r = await post_zip(admin, b"\x00" * (6 * MIB))
    assert r.status_code == 413, r.status_code


async def test_200_ficheros_si_201_no(admin: Client) -> None:
    def many(n: int, pkg: str) -> bytes:
        extra = {f"icons/i{i}.svg": SVG.encode() for i in range(n - 3)}
        return make_zip(files(pkg) | extra)

    r = await post_zip(admin, many(200, "cien"))
    assert r.status_code == 201, r.text[:300]
    await rejects(admin, many(201, "cien2"), 422, "zip_too_many")


def _yaml_pad(pkg: str, n: int, size: int) -> bytes:
    body = yaml.safe_dump([entity(pkg, f"T{n}")]).encode()
    rnd = random.Random(n)  # noqa: S311
    pad = bytes(rnd.choice(b"ab") for _ in range(max(0, size - len(body) - 3)))
    return body + b"\n# " + pad


def _big(pkg: str, total: int) -> bytes:
    """Zip con ~`total` bytes descomprimidos repartidos en yaml de ≤ 256 KiB (tope por YAML, ratio ~8)."""
    members = dict(files(pkg))
    members.pop("entities/main.yaml")
    fixed = sum(len(v) for v in members.values())
    left = total - fixed
    i = 0
    while left > 0:
        size = min(256 * 1024 - 1024, left)  # MAX_YAML_BYTES: F6 sec F51
        members[f"entities/e{i}.yaml"] = _yaml_pad(pkg, i, size)
        left -= len(members[f"entities/e{i}.yaml"])
        i += 1
    # ajuste exacto: añade o quita en el último
    cur = sum(len(v) for v in members.values())
    last = f"entities/e{i - 1}.yaml"
    members[last] = (
        members[last][: len(members[last]) - (cur - total)]
        if cur > total
        else (members[last] + b"a" * (total - cur))
    )
    return make_zip(members)


async def test_tope_de_20_mib_descomprimidos(admin: Client) -> None:
    ok = _big("grande", 20 * MIB)
    r = await post_zip(admin, ok)
    assert r.status_code == 201, (r.status_code, r.text[:300])
    over = _big("grande2", 20 * MIB + 1)
    await rejects(admin, over, 422, "zip_bomb", "zip_too_many")


async def test_proporcion_mayor_de_100_es_bomba(admin: Client) -> None:
    members = files("bomba") | {"entities/relleno.yaml": b"# " + b"a" * (900 * 1024) + b"\n[]\n"}
    r = await post_zip(admin, make_zip(members))
    assert r.status_code == 422 and r.json()["detail"] == "zip_bomb", r.text[:300]


async def test_proporcion_moderada_no_es_bomba(admin: Client) -> None:
    rnd = random.Random(3)  # noqa: S311
    pad = bytes(rnd.choice(b"abcdefghijklmnop") for _ in range(200_000))
    members = files("calma") | {"entities/relleno.yaml": b"# " + pad + b"\n[]\n"}
    r = await post_zip(admin, make_zip(members))
    assert r.status_code in (201, 422), r.text[:200]
    if r.status_code == 422:
        assert r.json()["detail"] != "zip_bomb"
