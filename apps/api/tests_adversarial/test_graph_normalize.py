"""Normalizadores de value_norm y fusión por valor equivalente (F1.md §4, F1-08)."""

import pytest
from graph_helpers import add_ents, catalog, ent, id_map

DOMAIN = [
    ("Ejemplo.COM.", "ejemplo.com"),
    ("EXAMPLE.com", "example.com"),
    ("a.b.c.d.example.org.", "a.b.c.d.example.org"),
    ("bücher.de", "xn--bcher-kva.de"),
    ("BÜCHER.DE.", "xn--bcher-kva.de"),
    ("münchen.example", "xn--mnchen-3ya.example"),
    ("日本語.jp", "xn--wgv71a119e.jp"),
    ("xn--bcher-kva.de", "xn--bcher-kva.de"),
]
IP = [
    ("rastro.IPv4Address", "192.168.1.1", "192.168.1.1"),
    ("rastro.IPv4Address", "8.8.8.8", "8.8.8.8"),
    ("rastro.IPv6Address", "2001:0DB8:0000:0000:0000:0000:0000:0001", "2001:db8::1"),
    ("rastro.IPv6Address", "2001:db8:0:0:1:0:0:1", "2001:db8::1:0:0:1"),
    ("rastro.IPv6Address", "::1", "::1"),
    ("rastro.IPv6Address", "FE80::ABCD", "fe80::abcd"),
    ("rastro.IPv6Address", "0:0:0:0:0:0:0:0", "::"),
]
EMAIL = [
    ("Foo.BAR@Example.COM", "foo.bar@example.com"),
    ("ADMIN@EJEMPLO.ES", "admin@ejemplo.es"),
    ("a+Tag@Mail.Org", "a+tag@mail.org"),
]
PHONE = [
    ("+34 600 123 456", "+34600123456"),
    ("600123456", "+34600123456"),
    ("600 12 34 56", "+34600123456"),
    ("(+34) 600-12-34-56", "+34600123456"),
    ("0034600123456", "+34600123456"),
    ("+1 (650) 253-0000", "+16502530000"),
]
URL = [
    ("HTTP://Example.COM:80/Path?Q=1#frag", "http://example.com/Path?Q=1"),
    ("https://EXAMPLE.com:443/a/B", "https://example.com/a/B"),
    ("https://example.com:8443/x", "https://example.com:8443/x"),
    ("http://example.com/x#a", "http://example.com/x"),
    ("HtTpS://Sub.Example.Com/CaSe", "https://sub.example.com/CaSe"),
]
HASH = [
    ("ABCDEF0123456789ABCDEF0123456789ABCDEF01", "abcdef0123456789abcdef0123456789abcdef01"),
    ("0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef"),
]
LOWER = [
    ("rastro.Person", "  Juan Pérez  ", "juan pérez"),
    ("rastro.Username", "JohnDOE", "johndoe"),
    ("rastro.Organization", "ACME Corp", "acme corp"),
]
NONE = [
    ("rastro.Phrase", "  Hola Mundo  ", "Hola Mundo"),
    ("rastro.Unknown", "\tMAYÚS y minús \n", "MAYÚS y minús"),
    ("rastro.Banner", "SSH-2.0-OpenSSH_8.9", "SSH-2.0-OpenSSH_8.9"),
]


def _create(g, type_id, value):
    ids, body = g.add(ent("a", type_id, value))
    return g.ents()[ids["a"]]


def _cases():
    for v, n in DOMAIN:
        yield "rastro.Domain", v, n
        yield "rastro.DNSName", v, n
    yield from IP
    for v, n in EMAIL:
        yield "rastro.EmailAddress", v, n
    for v, n in PHONE:
        yield "rastro.PhoneNumber", v, n
    for v, n in URL:
        yield "rastro.URL", v, n
    for v, n in HASH:
        yield "rastro.Hash", v, n
    yield from LOWER
    yield from NONE


@pytest.mark.parametrize(("type_id", "value", "norm"), list(_cases()))
def test_value_norm(g, type_id, value, norm):
    e = _create(g, type_id, value)
    assert e["value_norm"] == norm
    assert e["type_id"] == type_id


@pytest.mark.parametrize(("type_id", "value", "norm"), list(_cases()))
def test_value_property_equals_value_norm(g, type_id, value, norm):
    """«La propiedad de valor siempre es igual a value_norm: el servidor la pone»."""
    e = _create(g, type_id, value)
    vp = catalog(g.api)[type_id]["value_property"]
    assert e["properties"].get(vp) == e["value_norm"]


def test_original_value_is_preserved_for_display(g):
    e = _create(g, "rastro.Domain", "Ejemplo.COM.")
    assert e["value"] == "Ejemplo.COM."
    e = _create(g, "rastro.EmailAddress", "Foo@BAR.com")
    assert e["value"] == "Foo@BAR.com"


def test_client_cannot_override_value_property(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "real.com", properties={"fqdn": "falso.com"}))
    e = g.ents()[ids["a"]]
    assert e["properties"]["fqdn"] == e["value_norm"] == "real.com"


@pytest.mark.parametrize(
    "variant", ["EJEMPLO.com", "ejemplo.com.", "Ejemplo.Com.", " ejemplo.com "]
)
def test_domain_variants_merge_into_one(g, variant):
    ids, _ = g.add(ent("a", "rastro.Domain", "ejemplo.com"))
    ids2, body = g.add(ent("b", "rastro.Domain", variant))
    assert ids2["b"] == ids["a"]
    assert len(g.ents()) == 1
    assert next(e for e in body["results"][0]["effects"] if e["kind"] == "id_map")["merged"] is True


def test_idn_unicode_and_punycode_merge(g):
    ids, _ = g.add(ent("a", "rastro.Domain", "bücher.de"))
    ids2, _ = g.add(ent("b", "rastro.Domain", "XN--BCHER-KVA.DE."))
    assert ids2["b"] == ids["a"]
    assert len(g.ents()) == 1


def test_ipv6_spellings_merge(g):
    ids, _ = g.add(ent("a", "rastro.IPv6Address", "2001:db8::1"))
    ids2, _ = g.add(ent("b", "rastro.IPv6Address", "2001:0DB8:0:0:0:0:0:1"))
    assert ids2["b"] == ids["a"]
    assert len(g.ents()) == 1


def test_ipv4_leading_zeros_never_500(g):
    """Contrato: «sin ceros a la izquierda». Se admite normalizar o rechazar, nunca 500."""
    r = g.post([add_ents(ent("a", "rastro.IPv4Address", "192.168.001.001"))])
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert e["value_norm"] == "192.168.1.1"


@pytest.mark.parametrize(
    ("type_id", "value"),
    [
        ("rastro.IPv4Address", "999.1.1.1"),
        ("rastro.IPv4Address", "2001:db8::1"),
        ("rastro.IPv6Address", "1.2.3.4"),
        ("rastro.IPv4Address", "not-an-ip"),
        ("rastro.IPv4Address", "1.2.3"),
        ("rastro.IPv6Address", "2001:db8::1::1"),
    ],
)
def test_ip_type_validation(g, type_id, value):
    r = g.post([add_ents(ent("a", type_id, value))])
    assert r.status_code == 422, r.text
    assert g.version_now() == 0


@pytest.mark.parametrize("variant", ["FOO@bar.com", "foo@BAR.COM", "Foo@Bar.Com"])
def test_email_case_variants_merge(g, variant):
    ids, _ = g.add(ent("a", "rastro.EmailAddress", "foo@bar.com"))
    ids2, _ = g.add(ent("b", "rastro.EmailAddress", variant))
    assert ids2["b"] == ids["a"] and len(g.ents()) == 1


@pytest.mark.parametrize(
    "variant", ["+34 600 123 456", "600123456", "0034 600 12 34 56", "(+34) 600-123-456"]
)
def test_phone_variants_merge(g, variant):
    ids, _ = g.add(ent("a", "rastro.PhoneNumber", "+34600123456"))
    ids2, _ = g.add(ent("b", "rastro.PhoneNumber", variant))
    assert ids2["b"] == ids["a"] and len(g.ents()) == 1


def test_phone_unparseable_falls_back_to_digits_and_plus(g):
    e = _create(g, "rastro.PhoneNumber", "ext. 12-34 abc")
    assert e["value_norm"].lstrip("+").isdigit() or e["value_norm"] == ""
    assert set(e["value_norm"]) <= set("+0123456789")


@pytest.mark.parametrize(
    "variant", ["HTTP://EXAMPLE.COM:80/a", "http://example.com/a#x", "http://example.com:80/a"]
)
def test_url_variants_merge(g, variant):
    ids, _ = g.add(ent("a", "rastro.URL", "http://example.com/a"))
    ids2, _ = g.add(ent("b", "rastro.URL", variant))
    assert ids2["b"] == ids["a"] and len(g.ents()) == 1


def test_url_path_case_is_significant(g):
    g.add(ent("a", "rastro.URL", "http://example.com/Admin"))
    g.add(ent("b", "rastro.URL", "http://example.com/admin"))
    assert len(g.ents()) == 2


def test_url_non_default_port_is_significant(g):
    g.add(ent("a", "rastro.URL", "http://example.com/a"))
    g.add(ent("b", "rastro.URL", "http://example.com:8080/a"))
    assert len(g.ents()) == 2


def test_hash_case_variants_merge(g):
    h = "ABCDEF0123456789ABCDEF0123456789"
    ids, _ = g.add(ent("a", "rastro.MD5Hash", h))
    ids2, _ = g.add(ent("b", "rastro.MD5Hash", h.lower()))
    assert ids2["b"] == ids["a"] and len(g.ents()) == 1


@pytest.mark.parametrize("value", ["zz-not-hex", "abc xyz", "0xDEADBEEF"])
def test_hash_non_hex_is_rejected_or_sanitised(g, value):
    r = g.post([add_ents(ent("a", "rastro.Hash", value))])
    assert r.status_code in (200, 422), r.text
    if r.status_code == 200:
        (e,) = g.ents().values()
        assert all(c in "0123456789abcdef" for c in e["value_norm"]), e["value_norm"]


def test_lower_normalizer_keeps_non_ascii_equivalence(g):
    ids, _ = g.add(ent("a", "rastro.Person", "JOSÉ Núñez"))
    ids2, _ = g.add(ent("b", "rastro.Person", "josé núñez"))
    assert ids2["b"] == ids["a"]


def test_none_normalizer_is_case_sensitive(g):
    g.add(ent("a", "rastro.Phrase", "Hola"))
    g.add(ent("b", "rastro.Phrase", "hola"))
    assert len(g.ents()) == 2


def test_none_normalizer_trims_whitespace_merges(g):
    ids, _ = g.add(ent("a", "rastro.Phrase", "hola"))
    ids2, _ = g.add(ent("b", "rastro.Phrase", "  hola\t"))
    assert ids2["b"] == ids["a"]


@pytest.mark.parametrize("value", ["   ", "\t\n", " ", ""])
def test_blank_values_rejected(g, value):
    r = g.post([add_ents(ent("a", "rastro.Phrase", value))])
    assert r.status_code == 422, r.text


def test_every_catalog_sample_value_is_accepted_and_normalized(g):
    cat = catalog(g.api)
    bad = []
    for tid, t in cat.items():
        r = g.post([add_ents(ent("a", tid, t["sample_value"]))])
        if r.status_code != 200:
            bad.append((tid, t["sample_value"], r.status_code, r.text[:120]))
            continue
        g.version = r.json()["version"]
    assert not bad, bad


def test_catalog_normalizers_are_known_and_valued(g):
    cat = catalog(g.api)
    allowed = {"none", "lower", "domain", "ip", "email", "phone_e164", "url", "hash"}
    for tid, t in cat.items():
        assert t["normalizer"] in allowed, tid
        assert t["value_property"], tid
        if tid != "rastro.Unknown":
            assert t["ancestors"][-1] == "rastro.Unknown", tid
            assert t["ancestors"][0] == t["base"], tid


def test_normalization_is_idempotent(g):
    """Re-enviar el valor ya normalizado no cambia value_norm ni crea otra entidad."""
    ids, _ = g.add(ent("a", "rastro.Domain", "BÜCHER.de."))
    e = g.ents()[ids["a"]]
    ids2, _ = g.add(ent("b", "rastro.Domain", e["value_norm"]))
    assert ids2["b"] == ids["a"]
    assert g.ents()[ids["a"]]["value_norm"] == e["value_norm"]


def test_value_norm_for_same_value_different_types_not_conflated(g):
    """MX y NS son hermanas bajo DNSName: mismo valor, no se fusionan."""
    g.add(
        ent("a", "rastro.MXRecord", "mx.example.com"), ent("b", "rastro.NSRecord", "mx.example.com")
    )
    assert len(g.ents()) == 2


def test_idmap_for_distinct_entities_all_unmerged(g):
    ids, body = g.add(*[ent(f"t{i}", "rastro.Domain", f"d{i}.com") for i in range(20)])
    assert len(set(ids.values())) == 20
    assert all(e["merged"] is False for e in body["results"][0]["effects"] if e["kind"] == "id_map")
    assert id_map(body["results"][0]) == ids
