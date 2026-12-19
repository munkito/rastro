"""Pruebas adversariales de `rastro_sdk.safe_io` (F4a-06, F4a-03; PLAN §1.5, ADR 0010).

Escritas contra el contrato, sin ver la implementación. Requisito atacado: un fichero hostil (ZIP, XML, CSV, XLSX)
da `FormatError` con código estable, nunca otra excepción, nunca memoria agotada ni tiempos desmedidos, y las
celdas que empiezan como fórmula se neutralizan.
"""

import io
import random
import warnings
import zipfile

import pytest
from adv_safe_helpers import (
    CODE_RE,
    MB,
    bomb_zip,
    bounded,
    expect_zip_error,
    lie_size,
    make_zip,
    open_and_read,
)

from rastro_sdk.safe_io import FormatError, Limits, open_zip, parse_xml

# --------------------------------------------------------------------------------------------- ZIP: rutas

BAD_NAMES = [
    "../x", "a/../../x", "/etc/x", "C:\\x", "C:/x", "c:x", "a\\..\\x", "..\\x", "a\\b", "\\\\srv\\share\\x",
    "./../x", "dir/../../x", "a/./../../x", "/", "..", "a/..",
]  # fmt: skip


@pytest.mark.parametrize("name", BAD_NAMES)
def test_zip_rutas_peligrosas(name: str) -> None:
    expect_zip_error(make_zip({name: b"x"}))


def test_zip_nombre_con_nul() -> None:
    raw = make_zip({"aXb.txt": b"x"}).replace(b"aXb.txt", b"a\x00b.txt")
    expect_zip_error(raw)


def test_zip_ruta_mala_entre_buenas() -> None:
    expect_zip_error(make_zip({"ok/a.txt": b"1", "ok/b.txt": b"2", "../evil": b"3"}))


@pytest.mark.parametrize(
    "name", ["a.txt", "dir/", "dir/f.txt", "é ñ/ü.txt", "a b/c d.txt", "..a/b..c", "a..b"]
)
def test_zip_nombres_legitimos_no_se_rechazan(name: str) -> None:
    z = open_zip(make_zip({name: b"x"}))
    if not name.endswith("/"):  # las entradas de directorio pueden omitirse
        assert name in z.names()


def test_zip_enlace_simbolico() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("ok.txt", b"1")
        zi = zipfile.ZipInfo("link")
        zi.create_system = 3
        zi.external_attr = 0o120777 << 16
        zf.writestr(zi, "/etc/passwd")
    expect_zip_error(buf.getvalue())


def test_zip_fichero_normal_con_atributos_unix_pasa() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("f.txt")
        zi.create_system = 3
        zi.external_attr = 0o100644 << 16
        zf.writestr(zi, b"hola")
    assert open_and_read(buf.getvalue()) == {"f.txt": b"hola"}


def test_zip_cifrado() -> None:
    b = bytearray(make_zip({"s.txt": b"cifrado?"}))
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        i = b.find(sig)
        b[i + off] |= 0x1  # bit 0 de las banderas = entrada cifrada
    assert zipfile.ZipFile(io.BytesIO(bytes(b))).infolist()[0].flag_bits & 1
    expect_zip_error(bytes(b))


def test_zip_entradas_duplicadas() -> None:
    buf = io.BytesIO()
    with warnings.catch_warnings(), zipfile.ZipFile(buf, "w") as zf:
        warnings.simplefilter("ignore")
        zf.writestr("a.txt", b"bueno")
        zf.writestr("a.txt", b"malo")
    expect_zip_error(buf.getvalue())


def test_zip_duplicado_por_mayusculas_o_normalizacion_no_revienta() -> None:
    try:
        open_and_read(make_zip({"A.txt": b"1", "a.txt": b"2"}))
    except FormatError:
        pass


# ---------------------------------------------------------------------------------------- ZIP: límites


def test_zip_10000_ficheros_pasa_y_10001_no() -> None:
    ok = make_zip({f"f{i}": b"" for i in range(10_000)})
    assert len(open_zip(ok).names()) == 10_000
    bad = make_zip({f"f{i}": b"" for i in range(10_001)})
    expect_zip_error(bad)


def test_zip_limite_de_ficheros_configurable() -> None:
    lim = Limits(zip_max_files=3)
    assert len(open_and_read(make_zip({f"f{i}": b"x" for i in range(3)}), lim)) == 3
    expect_zip_error(make_zip({f"f{i}": b"x" for i in range(4)}), lim)


def test_zip_bomba_de_proporcion_cabecera_veraz() -> None:
    with bounded():
        expect_zip_error(bomb_zip(250 * MB), code="zip_bomb")


@pytest.mark.parametrize("claimed", [1, 1000, 10 * MB, 0xFFFFFFFE])
def test_zip_bomba_con_cabecera_que_miente(claimed: int) -> None:
    data = lie_size(bomb_zip(250 * MB), claimed)
    with bounded():
        try:
            out = open_and_read(data)
        except FormatError as e:
            assert CODE_RE.match(e.code)
            return
    # si lo lee, nunca más de lo que cabe en el tope total
    assert sum(len(v) for v in out.values()) <= 200 * MB


def test_zip_cabecera_que_declara_enorme_para_fichero_pequeno() -> None:
    data = lie_size(make_zip({"a.txt": b"hola"}), 0xFFFFFFFE)
    try:
        out = open_and_read(data)
    except FormatError:
        return
    assert len(out["a.txt"]) <= 4


def test_zip_bomba_de_tamano_total_con_proporcion_baja() -> None:
    rnd = random.Random(7)
    block = bytearray(MB)
    for i in range(0, MB, 10):
        block[i] = rnd.randrange(256)
    block = bytes(block)
    ratio = MB / len(zlib_compress(block))
    if ratio >= 90:
        pytest.skip("la muestra comprime demasiado para probar solo el total")
    data = make_zip({f"p{i}.bin": block for i in range(210)})
    with bounded(max_s=60):
        expect_zip_error(data)


def zlib_compress(b: bytes) -> bytes:
    import zlib

    return zlib.compress(b, 6)


def test_zip_total_justo_en_el_limite_y_uno_mas() -> None:
    lim = Limits(zip_max_total=1_000_000, zip_max_ratio=100_000)
    assert (
        sum(
            map(
                len,
                open_and_read(make_zip({"a": b"\0" * 500_000, "b": b"\0" * 500_000}), lim).values(),
            )
        )
        == 1_000_000
    )
    expect_zip_error(make_zip({"a": b"\0" * 500_000, "b": b"\0" * 500_001}), lim)


def test_zip_total_se_acumula_entre_lecturas() -> None:
    lim = Limits(zip_max_total=300_000, zip_max_ratio=100_000)
    z = open_zip(make_zip({"a": b"\0" * 100_000}), lim)
    with pytest.raises(FormatError):
        for _ in range(5):
            z.read("a")


def test_zip_ratio_configurable() -> None:
    lim = Limits(zip_max_ratio=5)
    expect_zip_error(make_zip({"a": b"\0" * 100_000}), lim, code="zip_bomb")


def test_zip_anidado_con_bomba_dentro() -> None:
    inner = bomb_zip(250 * MB)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("inner.zip", inner)
    z = open_zip(buf.getvalue())
    blob = z.read("inner.zip")
    with bounded(), pytest.raises(FormatError):
        open_and_read(blob)


def test_zip_anidado_profundo_no_revienta() -> None:
    data = b"hola"
    for _ in range(50):
        data = make_zip({"n.zip": data})
    for _ in range(50):
        data = open_zip(data).read("n.zip")
    assert data == b"hola"


# --------------------------------------------------------------------------- ZIP: truncado y basura


def test_zip_truncado_en_cada_punto() -> None:
    good = make_zip({"a.txt": b"hola" * 100, "b/c.txt": b"x" * 1000})
    for cut in sorted(
        {0, 1, 3, 4, 10, 22, 30, 50, len(good) // 2, len(good) - 22, len(good) - 5, len(good) - 1}
    ):
        expect_zip_error(good[:cut])


@pytest.mark.parametrize(
    "data",
    [b"", b"PK", b"PK\x03\x04", b"\x00" * 100, b"not a zip" * 50, b"PK\x05\x06" + b"\xff" * 18],
)
def test_zip_basura(data: bytes) -> None:
    try:
        open_and_read(data)
    except FormatError as e:
        assert CODE_RE.match(e.code)


def test_zip_vacio_valido_no_revienta() -> None:
    assert open_and_read(make_zip({})) == {}


def test_zip_crc_corrupto() -> None:
    good = bytearray(make_zip({"a.txt": b"hola mundo" * 50}))
    i = good.find(b"PK\x01\x02")
    good[i + 16 : i + 20] = b"\x00\x00\x00\x00"
    expect_zip_error(bytes(good))


def test_zip_flujo_deflate_corrupto_da_formaterror() -> None:
    rnd = random.Random(8)
    good = make_zip({"a.txt": b" ".join(b"palabra%d" % rnd.randrange(50) for _ in range(800))})
    start = good.find(b"a.txt") + 5
    for off in (0, 2, 4, 6, 10, 20, 40):
        b = bytearray(good)
        for k in range(8):
            b[start + off + k] ^= 0xFF
        expect_zip_error(bytes(b))


def test_zip_leer_miembro_inexistente() -> None:
    z = open_zip(make_zip({"a.txt": b"x"}))
    with pytest.raises(FormatError):
        z.read("no_esta.txt")


def test_zip_fuzz_solo_formaterror() -> None:
    rnd = random.Random(1234)
    good = make_zip({"a.txt": b"hola" * 100, "d/b.txt": b"x" * 500, "c.csv": b"a,b\n1,2\n"})
    for _ in range(600):
        b = bytearray(good)
        for _ in range(rnd.randint(1, 8)):
            b[rnd.randrange(len(b))] = rnd.randrange(256)
        if rnd.random() < 0.2:
            b = b[: rnd.randrange(len(b))]
        try:
            open_and_read(bytes(b))
        except FormatError:
            pass


# ------------------------------------------------------------------------------------------------ XML

DTDS = [
    b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><r>&x;</r>',
    b'<?xml version="1.0"?><!DOCTYPE r SYSTEM "http://127.0.0.1:1/x.dtd"><r/>',
    b'<!DOCTYPE r [<!ENTITY % p SYSTEM "http://127.0.0.1:1/p">%p;]><r/>',
    b"<!DOCTYPE r [<!ENTITY % a \"<!ENTITY b 'c'>\"> %a;]><r>&b;</r>",
    b"<!DOCTYPE\tr [<!ENTITY x 'y'>]><r>&x;</r>",
    b"<!DOCTYPE    r[<!ENTITY x 'y'>]><r>&x;</r>",
    b"\xef\xbb\xbf<!DOCTYPE r [<!ENTITY x 'y'>]><r>&x;</r>",
    b"  \n\t<!DOCTYPE r><r/>",
    b"<?xml version='1.0'?><!-- c --><!DOCTYPE r><r/>",
    b"<!DOCTYPE r><r/>",
    b'<!DOCTYPE r [<!ELEMENT r ANY><!ENTITY x "y">]><r>&x;</r>',
]


@pytest.mark.parametrize(
    "xml",
    [b"<!doctype r [<!ENTITY x 'y'>]><r>&x;</r>", b"<!DocType\nr [<!ENTITY x 'y'>]><r>&x;</r>"],
)
def test_xml_doctype_en_mayusculas_raras(xml: bytes) -> None:
    with pytest.raises(
        FormatError
    ) as ei:  # no es XML válido: vale xml_invalid o xml_forbidden, nunca entrar
        parse_xml(xml)
    assert ei.value.code in {"xml_forbidden", "xml_invalid"}


def laughs(depth: int = 9, fan: int = 10) -> bytes:
    ents = ['<!ENTITY l0 "lol">'] + [
        f'<!ENTITY l{i} "' + f"&l{i - 1};" * fan + '">' for i in range(1, depth + 1)
    ]
    return f'<?xml version="1.0"?><!DOCTYPE r [{"".join(ents)}]><r>&l{depth};</r>'.encode()


@pytest.mark.parametrize("xml", DTDS + [laughs(), laughs(30, 3)])
def test_xml_dtd_y_entidades_prohibidas(xml: bytes) -> None:
    with bounded(max_mb=200, max_s=10), pytest.raises(FormatError) as ei:
        parse_xml(xml)
    assert ei.value.code == "xml_forbidden"


@pytest.mark.parametrize("enc", ["utf-16", "utf-16-le", "utf-16-be", "utf-32"])
@pytest.mark.parametrize("decl", [True, False])
def test_xml_utf16_con_dtd(enc: str, decl: bool) -> None:
    head = f'<?xml version="1.0" encoding="{enc}"?>' if decl else ""
    txt = head + "<!DOCTYPE r [<!ENTITY x 'y'>]><r>&x;</r>"
    with pytest.raises(FormatError):
        parse_xml(txt.encode(enc))


def test_xml_utf16_billion_laughs() -> None:
    with bounded(max_mb=200, max_s=10), pytest.raises(FormatError):
        parse_xml(laughs().decode().replace("?>", ' encoding="utf-16"?>', 1).encode("utf-16"))


def test_xml_xinclude_no_se_expande() -> None:
    x = (
        b'<r xmlns:xi="http://www.w3.org/2001/XInclude">'
        b'<xi:include href="file:///etc/passwd" parse="text"/></r>'
    )
    try:
        root = parse_xml(x)
    except FormatError:
        return
    import xml.etree.ElementTree as ET

    assert b"root:" not in ET.tostring(root)


def test_xml_valido_se_lee() -> None:
    root = parse_xml(b'<?xml version="1.0" encoding="UTF-8"?><r a="1"><c>hola &amp; &lt;</c></r>')
    assert root.tag == "r" and root.find("c").text == "hola & <"


def test_xml_entidades_predefinidas_ok_pero_no_desbordadas() -> None:
    with bounded(max_mb=200), pytest.raises(FormatError):
        parse_xml(b"<r>&undefined;</r>")


def test_xml_muy_profundo() -> None:
    n = 100_000
    data = b"<a>" * n + b"</a>" * n
    with bounded(max_mb=500, max_s=30):
        try:
            parse_xml(data)
        except FormatError:
            pass


def test_xml_atributo_gigante() -> None:
    data = b'<r a="' + b"x" * (30 * MB) + b'"/>'
    with bounded(max_mb=300, max_s=30):
        try:
            parse_xml(data)
        except FormatError:
            pass


def test_xml_muchos_atributos_y_hermanos() -> None:
    data = b"<r " + b" ".join(b'a%d="1"' % i for i in range(50_000)) + b"/>"
    with bounded(max_s=30):
        try:
            parse_xml(data)
        except FormatError:
            pass


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"<a>",
        b"</a>",
        b"\x00\x01\x02",
        b"<a><b></a></b>",
        b"<a b=c/>",
        b"plain text",
        b"<?xml?>",
        b"<a>\x00</a>",
    ],
)
def test_xml_malformado(data: bytes) -> None:
    with pytest.raises(FormatError) as ei:
        parse_xml(data)
    assert CODE_RE.match(ei.value.code)


def test_xml_fuzz_solo_formaterror() -> None:
    rnd = random.Random(99)
    good = b'<?xml version="1.0"?><graphml xmlns="x"><graph id="g"><node id="n0"><data key="k">v</data></node></graph></graphml>'
    for _ in range(800):
        b = bytearray(good)
        for _ in range(rnd.randint(1, 6)):
            op = rnd.randrange(3)
            i = rnd.randrange(len(b))
            if op == 0:
                b[i] = rnd.randrange(256)
            elif op == 1:
                b[i : i + rnd.randint(1, 5)] = b""
            else:
                b[i:i] = rnd.choice(
                    [b"<!DOCTYPE", b"&", b"<", b"]]>", b"\xff\xfe", b"&x;", b"<![CDATA["]
                )
        try:
            parse_xml(bytes(b))
        except FormatError:
            pass
