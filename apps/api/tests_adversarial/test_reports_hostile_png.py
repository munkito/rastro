"""F4b-06: el PNG que manda el navegador (`image_png`): validado, acotado y recodificado.

Solo contrato: `docs/api/F4b.md` §2, `docs/REQUIREMENTS.md` (F4b-06) y el plan interno de F4b §1.3.
Un PNG inválido, enorme o que no sea PNG da 422 `bad_image`; por encima de 28 MiB de cuerpo, 413.
"""
# ruff: noqa: F811

import io
import os
import re
import time
import zipfile
import zlib

import pytest
from report_hostile_fixtures import listener, new_graph, rcase, small_graph  # noqa: F401
from report_hostile_helpers import (
    alive,
    b64,
    chunk,
    docx_raw_xml,
    ihdr,
    make_report,
    no_leaks,
    pdf_pages,
    png,
    request_report,
    settle_report,
    squash,
    text_chunk,
)

MIB = 1024 * 1024
CANARY = "CANARY-TEXT-9f3a7c"
TRAILER = b"TRAILERCANARY-7d1e<script>alert(1)</script>"


def assert_bad_image(resp):
    assert resp.status_code == 422, f"{resp.status_code}: {resp.text[:300]}"
    assert "bad_image" in resp.text, resp.text[:300]
    no_leaks(resp.text)


def post(api, g, image, **kw):
    return request_report(api, g.gid, "core.pdf", image_png=image, **kw)


def done_or_fail(api, resp):
    assert resp.status_code == 202, f"{resp.status_code}: {resp.text[:300]}"
    from report_hostile_helpers import wait_report

    st = wait_report(api, resp.json()["id"])
    assert st["status"] == "done", st
    return st


def image_png_bytes(docx: bytes) -> list[bytes]:
    z = zipfile.ZipFile(io.BytesIO(docx))
    return [z.read(n) for n in z.namelist() if n.startswith("word/media/")]


# ---------------------------------------------------------------- no es un PNG


@pytest.mark.parametrize(
    "image",
    [
        "!!!no es base64!!!",
        "iVBORw0KGgo===",
        "iVBO Rw0K\x00Ggo",
        "data:image/png;base64," + b64(png()),
        "http://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "../../etc/passwd",
        "<img src=x onerror=alert(1)>",
        "A",
    ],
    ids=["junk", "bad-padding", "nul", "data-uri", "url-meta", "url-file", "path", "html", "tiny"],
)
def test_not_base64_or_not_png(small_graph, analyst, image):
    """F4b-06: texto que no es base64 de un PNG (URL, ruta, HTML, data-URI) da 422 bad_image, sin trazas."""
    assert_bad_image(post(analyst.api, small_graph, image))


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("jpeg", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"),
        (
            "gif",
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;",
        ),
        (
            "bmp",
            b"BM"
            + b"\x3a\x00\x00\x00\x00\x00\x00\x00\x36\x00\x00\x00\x28\x00\x00\x00\x01\x00\x00\x00\x01\x00\x00\x00\x01\x00\x18\x00"
            + bytes(24),
        ),
        ("webp", b"RIFF\x24\x00\x00\x00WEBPVP8 " + bytes(28)),
        (
            "svg",
            b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"><image href="file:///etc/passwd"/></svg>',
        ),
        ("html", b"<html><script>alert(1)</script></html>"),
        ("pdf", b"%PDF-1.7\n1 0 obj<</Type/Catalog>>endobj\n%%EOF"),
        ("zip", b"PK\x03\x04" + bytes(40)),
        ("empty", b""),
        ("sig-only", b"\x89PNG\r\n\x1a\n"),
        ("sig-junk", b"\x89PNG\r\n\x1a\n" + b"garbage" * 50),
        ("sig-crlf-broken", b"\x89PNG\r\n\x1a" + b"\x0a"[:0] + bytes(60)),
        ("png-text-prefix", b"junk" + png()),
    ],
)
def test_other_formats_rejected(small_graph, analyst, name, raw):
    """F4b-06: JPEG, GIF, BMP, WebP, SVG, HTML, PDF, ZIP o un PNG sin cuerpo dan 422 bad_image aunque vengan en base64."""
    if not raw:
        pytest.skip("cadena vacía: el contrato no dice si equivale a «sin imagen»")
    assert_bad_image(post(analyst.api, small_graph, b64(raw)))


@pytest.mark.parametrize("bad", [123, 1.5, True, ["iVBOR"], {"a": 1}])
def test_image_png_wrong_json_type(small_graph, analyst, bad):
    """F4b-06: `image_png` que no es cadena (número, lista, objeto) da 422 y no 500."""
    r = post(analyst.api, small_graph, bad)
    assert r.status_code == 422, f"{r.status_code}: {r.text[:200]}"
    no_leaks(r.text)


# ---------------------------------------------------------------- PNG roto o con medidas hostiles


def test_truncated_png(small_graph, analyst):
    """F4b-06: un PNG cortado a mitad de los datos (con y sin IEND) da 422 bad_image."""
    noise = os.urandom(64 * (64 * 3 + 1))
    full = png(64, 64, idat=zlib.compress(noise, 0))
    for cut in (len(full) // 2, len(full) - 12, 45, 20):
        assert_bad_image(post(analyst.api, small_graph, b64(full[:cut])))


def test_corrupt_idat_data_and_crc(small_graph, analyst):
    """F4b-06: datos zlib corruptos o CRC de IDAT erróneo dan 422 bad_image."""
    assert_bad_image(post(analyst.api, small_graph, b64(png(8, 8, idat=b"\x78\x9cnot-zlib-data"))))
    good = png(8, 8)
    bad_crc = png(8, 8, crc_idat=0xDEADBEEF)
    assert good != bad_crc
    r = post(analyst.api, small_graph, b64(bad_crc))
    if r.status_code == 202:  # el contrato no exige comprobar el CRC: se recodifica igualmente
        done_or_fail(analyst.api, r)
    else:
        assert_bad_image(r)


def test_ihdr_with_impossible_values(small_graph, analyst):
    """F4b-06: IHDR con ancho/alto 0, profundidad o color imposibles o 2^31 px da 422 bad_image."""
    from report_hostile_helpers import SIG

    def mk(w, h, depth=8, color=2):
        return (
            SIG
            + ihdr(w, h, depth, color)
            + chunk(b"IDAT", zlib.compress(b"\x00" * 30))
            + chunk(b"IEND", b"")
        )

    cases = [
        mk(0, 4),
        mk(4, 0),
        mk(2**31, 1),
        mk(1, 2**31 - 1),
        mk(2**32 - 1, 2**32 - 1),
        mk(4, 4, depth=7),
        mk(4, 4, color=5),
        mk(4, 4, depth=1, color=6),
    ]
    for raw in cases:
        assert_bad_image(post(analyst.api, small_graph, b64(raw)))


def test_ihdr_missing_or_after_idat(small_graph, analyst):
    """F4b-06: un PNG sin IHDR, o con IDAT antes de IHDR, da 422 bad_image."""
    from report_hostile_helpers import SIG

    only_idat = SIG + chunk(b"IDAT", zlib.compress(b"\x00" * 30)) + chunk(b"IEND", b"")
    swapped = SIG + chunk(b"IDAT", zlib.compress(b"\x00" * 30)) + ihdr(4, 4) + chunk(b"IEND", b"")
    for raw in (only_idat, swapped):
        assert_bad_image(post(analyst.api, small_graph, b64(raw)))


@pytest.mark.parametrize(("w", "h"), [(8001, 1), (1, 8001), (8001, 8001), (20000, 20000)])
def test_over_8000_px_side(small_graph, analyst, w, h):
    """F4b-06: más de 8.000 px en un lado da 422 bad_image (1 bit por píxel: el PNG es pequeño)."""
    raw = png(w, h, depth=1, color=0)
    assert len(raw) < 6 * MIB
    assert_bad_image(post(analyst.api, small_graph, b64(raw)))


def test_pixel_cap_16_mpx(small_graph, analyst):
    """F1: 4.000 × 4.000 px (16 Mpx) es el máximo: se acepta; 8.000 × 8.000 da 422 bad_image."""
    assert_bad_image(post(analyst.api, small_graph, b64(png(8000, 8000, depth=1, color=0))))
    r = post(analyst.api, small_graph, b64(png(4000, 4000, depth=1, color=0)))
    done_or_fail(analyst.api, r)


@pytest.mark.parametrize("hdr_only", [True, False], ids=["idat-corto", "idat-real"])
def test_decompression_bomb_60000(small_graph, analyst, hdr_only):
    """F4b-06: IHDR 60000×60000 (con IDAT diminuto o con ceros reales que descomprimen a ~450 MB) da 422 rápido."""
    if hdr_only:
        raw = png(60000, 60000, idat=zlib.compress(b"\x00" * 16))
    else:
        raw = png(60000, 60000, depth=1, color=0)
    t0 = time.time()
    r = post(analyst.api, small_graph, b64(raw))
    assert_bad_image(r)
    assert time.time() - t0 < 30, "validar una bomba no debe tardar"
    alive(analyst.api)


def test_idat_inflates_far_beyond_header(small_graph, analyst):
    """F4b-06: IHDR 8×8 pero IDAT que descomprime a 1 GiB de ceros: no agota memoria ni cuelga la API."""
    co = zlib.compressobj(9)
    data = b"".join(co.compress(bytes(MIB)) for _ in range(1024)) + co.flush()
    assert len(data) < 3 * MIB
    raw = png(8, 8, idat=data)
    r = post(analyst.api, small_graph, b64(raw))
    assert r.status_code in (202, 422), f"{r.status_code}: {r.text[:200]}"
    no_leaks(r.text)
    if r.status_code == 202:
        done_or_fail(analyst.api, r)
    else:
        assert_bad_image(r)
    alive(analyst.api)


# ---------------------------------------------------------------- tamaños en bytes


def padded_png(total: int) -> bytes:
    """PNG válido de 4×4 con un chunk tEXt de relleno hasta ocupar exactamente `total` bytes."""

    def build(n: int) -> bytes:
        return png(4, 4, extra=chunk(b"tEXt", b"pad\x00" + b"x" * n))

    out = build(total - len(build(0)))
    assert len(out) == total, (len(out), total)
    return out


def test_png_of_exactly_20_mib_accepted(small_graph, analyst):
    """F4b-06: un PNG válido de exactamente 20 MiB se acepta (202) y el informe acaba en done."""
    r = post(analyst.api, small_graph, b64(padded_png(20 * MIB)))
    assert r.status_code == 202, f"{r.status_code}: {r.text[:300]}"
    done_or_fail(analyst.api, r)


def test_png_of_20_mib_plus_one_rejected(small_graph, analyst):
    """F4b-06: un PNG válido de 20 MiB + 1 byte da 422 bad_image."""
    assert_bad_image(post(analyst.api, small_graph, b64(padded_png(20 * MIB + 1))))


def test_body_over_28_mib_is_413(small_graph, analyst):
    """F4b-06: un cuerpo de más de 28 MiB da 413 body_too_large (sin intentar decodificarlo)."""
    r = post(analyst.api, small_graph, "A" * (29 * MIB))
    assert r.status_code == 413, f"{r.status_code}: {r.text[:200]}"
    assert "body_too_large" in r.text
    no_leaks(r.text)
    alive(analyst.api)


def test_huge_base64_between_20_and_28_mib_is_422(small_graph, analyst):
    """F4b-06: 26 MiB de base64 válido pero que no es PNG (ni cabe en 20 MiB) da 422 bad_image, no 413."""
    r = post(analyst.api, small_graph, "A" * (26 * MIB))
    assert_bad_image(r)


# ---------------------------------------------------------------- contenido del PNG: recodificado


def test_text_chunks_and_trailer_do_not_reach_output(small_graph, analyst, listener):
    """F4b-06: chunks tEXt con HTML y datos tras IEND no aparecen en el PDF ni en el DOCX (se recodifica)."""
    html = f'<img src="{listener.base}/png-meta.png"> {CANARY}'
    raw = png(
        16,
        16,
        extra=text_chunk("Comment", html)
        + text_chunk("Description", "<script>alert(1)</script>" + CANARY)
        + chunk(b"zTXt", b"Title\x00\x00" + zlib.compress(CANARY.encode()))
        + chunk(b"iTXt", b"Author\x00\x00\x00\x00\x00" + CANARY.encode()),
        trailer=TRAILER,
    )
    listener.hits.clear()
    _, pdf = make_report(analyst.api, small_graph.gid, "core.pdf", image_png=b64(raw))
    _, docx = make_report(analyst.api, small_graph.gid, "core.docx", image_png=b64(raw))
    assert CANARY.encode() not in pdf.content and b"TRAILERCANARY" not in pdf.content
    assert CANARY not in squash("\n".join(pdf_pages(pdf.content)))
    assert CANARY not in docx_raw_xml(docx.content)
    media = image_png_bytes(docx.content)
    assert media, "la imagen del grafo debe ir en el DOCX"
    for m in media:
        assert m.startswith(b"\x89PNG\r\n\x1a\n")
        assert CANARY.encode() not in m and b"TRAILERCANARY" not in m
        for tag in (b"tEXt", b"zTXt", b"iTXt"):
            assert tag not in m, f"el chunk {tag!r} sobrevive a la recodificación"
        assert m.rstrip(b"\x00").endswith(b"IEND\xaeB`\x82"), "datos tras IEND"
    assert listener.hits == []


def test_pdf_contains_the_image_and_no_remote_refs(small_graph, analyst, listener):
    """F4b-04/F4b-06: un PNG válido sale como imagen incrustada del PDF (no como enlace) y no se pide nada."""
    listener.hits.clear()
    _, pdf = make_report(analyst.api, small_graph.gid, "core.pdf", image_png=b64(png(32, 32)))
    from pypdf import PdfReader

    imgs = [im for p in PdfReader(io.BytesIO(pdf.content)).pages for im in p.images]
    assert imgs, "el PDF debe llevar la imagen"
    assert CANARY.encode() not in b"".join(i.data for i in imgs)
    assert listener.hits == []


def test_polyglot_png_zip_is_neutralised(small_graph, analyst):
    """F4b-06: un PNG con un ZIP/HTML pegado tras IEND (políglota) se acepta o rechaza, pero el resto no llega al informe."""
    raw = png(8, 8, trailer=b"PK\x03\x04" + b"<html><script>alert(1)</script></html>" + bytes(30))
    r = post(analyst.api, small_graph, b64(raw))
    assert r.status_code in (202, 422), r.text[:200]
    if r.status_code == 202:
        done_or_fail(analyst.api, r)
        r2 = settle_report(analyst.api, small_graph.gid, "core.docx", image_png=b64(raw))
        assert r2[0] is not None and r2[0]["status"] == "done"
        f = analyst.api.get(f"/api/reports/{r2[0]['id']}/file")
        assert f.status_code == 200
        for m in image_png_bytes(f.content):
            assert b"<script>" not in m and b"PK\x03\x04" not in m
    else:
        assert_bad_image(r)


def test_16bit_palette_and_alpha_pngs_accepted(small_graph, analyst):
    """F4b-06: PNG legítimos (16 bits, RGBA, gris con alfa) se aceptan: el filtro no debe rechazar lo válido."""
    for depth, color in ((16, 2), (8, 6), (8, 4), (16, 0)):
        r = post(analyst.api, small_graph, b64(png(12, 9, depth=depth, color=color)))
        assert r.status_code == 202, f"depth={depth} color={color}: {r.status_code} {r.text[:200]}"
        done_or_fail(analyst.api, r)


def test_rejected_image_does_not_block_next_report(small_graph, analyst):
    """F4b-06: tras un 422 bad_image no queda ningún informe «en marcha»: el siguiente informe se acepta."""
    assert_bad_image(post(analyst.api, small_graph, "no-es-png"))
    r = request_report(analyst.api, small_graph.gid, "core.pdf")
    assert r.status_code == 202, f"{r.status_code}: {r.text[:200]}"
    done_or_fail(analyst.api, r)


def test_error_bodies_never_echo_input(small_graph, analyst):
    """F4b-06: el 422 no devuelve la imagen enviada ni rutas internas (no eco de 1 MiB de entrada)."""
    marker = "ECHOMARK" + "Q" * 200
    r = post(analyst.api, small_graph, marker + "!" * 1000)
    assert_bad_image(r)
    assert marker not in r.text and len(r.text) < 2000
    assert not re.search(r"/(app|usr|home)/", r.text)
