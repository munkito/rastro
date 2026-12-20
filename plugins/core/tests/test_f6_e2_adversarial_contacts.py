"""Pruebas adversariales de F6-07: `core.web.contacts`.

Escritas contra REQUIREMENTS.md (F6-01, F6-02, F6-07) y el contrato, sin ver la implementación.
"""

from __future__ import annotations

import respx
from f6_e2_helpers import (
    CONTACTS,
    html,
    invoke,
    site,
    values_of,
)

# ---------- contacts ----------


@respx.mock
async def test_contacts_mailto_multiples_y_con_parametros() -> None:
    site(
        html(
            "<a href='mailto:a@x.com,b@x.com?subject=Hola&cc=c@x.com'>m</a>"
            "<a href='MAILTO:D@X.com'>m</a><a href='mailto:'>vacío</a>"
            "<a href='mailto:no-es-correo'>m</a>"
        )
    )
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    mails = {m.lower() for m in values_of(out, "rastro.EmailAddress")}
    assert exc is None
    assert {"a@x.com", "b@x.com", "d@x.com"} <= mails
    assert not any("?" in m or "subject" in m or m == "" or "no-es-correo" in m for m in mails)
    for o in out:
        assert o.link_label == "publicado en"


@respx.mock
async def test_contacts_texto_visible_y_exclusiones() -> None:
    """Cuentan mailto y texto visible; no script, style ni comentarios."""
    site(
        html(
            "<p>Escribe a visible@x.com</p><a href='mailto:visible@x.com'>v</a>"
            "<script>var e='script@x.com'; // 'otro@x.com'</script>"
            "<style>.a::after{content:'style@x.com'}</style>"
            "<!-- comentario@x.com --><!--<a href='mailto:comentado@x.com'>c</a>-->"
            "<p>Tel: 600 111 222</p>"
        )
    )
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert exc is None
    mails = values_of(out, "rastro.EmailAddress")
    assert mails == ["visible@x.com"]
    assert values_of(out, "rastro.PhoneNumber") == []


@respx.mock
async def test_contacts_bloques_adyacentes_no_se_pegan() -> None:
    """El texto de bloques distintos no se concatena: no nace un correo de dos párrafos."""
    site(html("<p>ana@x.com</p><p>contacto</p><div>b@y.org</div><div>fin</div>"))
    out, _, _ = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert sorted(values_of(out, "rastro.EmailAddress")) == ["ana@x.com", "b@y.org"]


@respx.mock
async def test_contacts_sin_repetir_aunque_cambie_la_forma() -> None:
    site(
        html(
            "<a href='mailto:ana@x.com'>1</a><a href='mailto:ana@x.com'>2</a>"
            "<p>ana@x.com ana@x.com</p>"
        )
    )
    out, _, _ = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert values_of(out, "rastro.EmailAddress") == ["ana@x.com"]


@respx.mock
async def test_contacts_ofuscado_no_inventa_direcciones() -> None:
    """Un 'ana [at] x.com' no debe dar una dirección inventada con caracteres sueltos."""
    site(html("<p>ana [at] x.com y ana (arroba) x.com y ana&#64;y.com</p>"))
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert exc is None
    for m in values_of(out, "rastro.EmailAddress"):
        assert " " not in m and "[" not in m and m.count("@") == 1


@respx.mock
async def test_contacts_telefonos_solo_de_tel() -> None:
    site(
        html(
            "<a href='tel:+34 600 111 222'>a</a><a href='tel:+34600111222'>a</a>"
            "<a href='TEL:+1-555-010-0199'>b</a><a href='tel:'>vacío</a>"
            "<a href='tel:abc'>letras</a><p>Llama al +34 911 222 333</p>"
        )
    )
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/")
    assert exc is None
    phones = values_of(out, "rastro.PhoneNumber")
    digits = {"".join(c for c in p if c.isdigit()) for p in phones}
    assert any(d.endswith("600111222") for d in digits)
    assert any(d.endswith("5550100199") for d in digits)
    assert not any(d.endswith("911222333") for d in digits)
    assert "" not in digits and not any("abc" in p for p in phones)
    assert len({d for d in digits if d.endswith("600111222")}) == 1


@respx.mock
async def test_contacts_limite() -> None:
    mails = "".join(f"<a href='mailto:u{i}@x.com'>x</a>" for i in range(50))
    tels = "".join(f"<a href='tel:+3460011{i:04d}'>x</a>" for i in range(50))
    site(html(mails + tels))
    out, _, exc = await invoke(CONTACTS, "rastro.URL", "https://example.com/", limit=5)
    assert exc is None and len(out) <= 5


@respx.mock
async def test_contacts_website_sin_esquema() -> None:
    """Un Website (host) se resuelve contra http(s) y encuentra contactos."""
    site(html("<a href='mailto:hola@example.com'>m</a>"))
    out, _, exc = await invoke(CONTACTS, "rastro.Website", "example.com")
    assert exc is None and values_of(out, "rastro.EmailAddress") == ["hola@example.com"]
