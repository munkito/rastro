"""F4b-03/F4b-06: PNG del navegador (formato, tamaño, píxeles) y validación del anuncio de imagen."""

import pytest
from report_helpers import (
    SLOW,
    MiB,
    b64,
    err_code,
    huge_dims_png,
    padded_png,
    png_b64,
    post_image,
    post_report,
    rand_uuid,
    request_ok,
    settle,
    tiny_png,
    wait_report,
)

# --- F4b-06: imagen PNG del navegador ---


def test_valid_png_is_accepted(small, u):
    """F4b-06: un PNG pequeño válido se acepta y el informe termina."""
    g, _ = small
    request_ok(u.api, g.gid, {"format": "core.pdf", "image_png": png_b64()})


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "!!!no-base64!!!",
        "iVBORw0KGgo",
        b64(b"not an image at all"),
        b64(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40),
        b64(tiny_png()[:30]),
        b64(tiny_png()[:-25]),
        b64(b"\xff\xd8\xff\xe0" + b"\x00" * 100),
        b64(b"GIF89a" + b"\x00" * 100),
        b64(b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>"),
        "data:image/png;base64," + png_b64(),
    ],
)
def test_fake_or_broken_png_is_422_bad_image(small, u, payload):
    """F4b-06: base64 inválido, no PNG o PNG truncado: 422 bad_image y sin informe."""
    g, _ = small
    r = post_report(u.api, g.gid, {"format": "core.pdf", "image_png": payload})
    if payload == "":
        assert r.status_code in (202, 422), r.text
        settle(u.api, r)
        return
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text
    r = post_report(u.api, g.gid)  # el cupo sigue libre
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"])


def test_png_with_corrupt_crc_is_rejected(small, u):
    """F4b-06: un PNG con el CRC de IDAT alterado se rechaza (verify de Pillow)."""
    g, _ = small
    data = bytearray(tiny_png())
    data[-20] ^= 0xFF
    r = post_report(u.api, g.gid, {"format": "core.pdf", "image_png": b64(bytes(data))})
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text


@pytest.mark.parametrize(("w", "h"), [(8001, 1), (1, 8001), (8001, 8001), (20000, 20000)])
def test_png_over_8000_px_is_422(small, u, w, h):
    """F4b-06: un PNG de más de 8.000 px por lado (o bomba de descompresión) da 422 bad_image."""
    g, _ = small
    r = post_report(u.api, g.gid, {"format": "core.pdf", "image_png": b64(huge_dims_png(w, h))})
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text


def test_png_of_exactly_16_mpx_is_accepted_and_more_is_422(small, u):
    """F1: el tope son 16 Mpx en total (4.000 × 4.000 se acepta; 8.000 × 8.000 ya no)."""
    g, _ = small
    r = post_report(
        u.api, g.gid, {"format": "core.pdf", "image_png": b64(huge_dims_png(8000, 8000))}
    )
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text
    r = post_report(
        u.api, g.gid, {"format": "core.pdf", "image_png": b64(huge_dims_png(4000, 4000))}
    )
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"], SLOW)


def test_png_over_20_mib_is_422_and_exactly_20_mib_is_ok(small, u):
    """F4b-06: un PNG de 20 MiB + 1 byte da 422 bad_image; de 20 MiB exactos se acepta."""
    g, _ = small
    r = post_report(
        u.api, g.gid, {"format": "core.pdf", "image_png": b64(padded_png(20 * MiB + 1))}
    )
    assert r.status_code == 422 and err_code(r) == "bad_image", r.text
    r = post_report(u.api, g.gid, {"format": "core.pdf", "image_png": b64(padded_png(20 * MiB))})
    assert r.status_code == 202, r.text
    wait_report(u.api, r.json()["id"], SLOW)


# --- F4b-03: validación del anuncio de imagen ---


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("format", "jpg"),
        ("format", "PNG"),
        ("format", ""),
        ("format", 1),
        ("format", None),
        ("scope", "all"),
        ("scope", "View"),
        ("scope", 0),
        ("scope", None),
        ("entities", -1),
        ("entities", 1_000_001),
        ("entities", 10**30),
        ("entities", 1.5),
        ("entities", "5"),
        ("entities", True),
        ("entities", None),
        ("entities", [1]),
        ("legend", "yes"),
        ("legend", 1),
        ("legend", None),
        ("legend", []),
    ],
)
def test_image_export_bad_fields_are_422(small, u, field, value):
    """F4b-03: formato, alcance, entidades o leyenda fuera del contrato: 422."""
    g, _ = small
    r = post_image(u.api, g.gid, **{field: value})
    assert r.status_code == 422, r.text
    assert "Traceback" not in r.text


@pytest.mark.parametrize("n", [0, 1, 1_000_000])
def test_image_export_entities_boundaries_ok(small, u, n):
    """F4b-03: 0, 1 y 1.000.000 entidades son válidos (201)."""
    g, _ = small
    r = post_image(u.api, g.gid, entities=n)
    assert r.status_code == 201 and r.json() == {"ok": True}, r.text


def test_image_export_extra_field_is_422(small, u):
    """F4b-03: «Otro campo: 422»."""
    g, _ = small
    r = post_image(u.api, g.gid, extra="x")
    assert r.status_code == 422, r.text
    r = post_image(u.api, g.gid, graph_id=rand_uuid())
    assert r.status_code == 422, r.text


@pytest.mark.parametrize("raw", [b"", b"{", b"[]", b"null", b'"x"', b"{}"])
def test_image_export_malformed_bodies_are_422(small, u, raw):
    """F4b-03: cuerpo vacío, roto, no objeto o con campos que faltan: 422."""
    g, _ = small
    r = u.api.post(
        f"/api/graphs/{g.gid}/image-exports",
        content=raw,
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422, r.text


def test_image_export_huge_body_is_rejected(small, u):
    """F4b-03: un cuerpo de 5 MiB de basura se rechaza (413 o 422), sin 5xx."""
    g, _ = small
    r = u.api.post(
        f"/api/graphs/{g.gid}/image-exports",
        content=b'{"format":"png","x":"' + b"A" * (5 * MiB) + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code in (413, 422), r.status_code
