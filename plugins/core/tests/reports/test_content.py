"""Contenido común de los informes (F4b-PLAN §1.2): qué lleva y en qué orden, sin formato."""

from rep_helpers import content_module, ent, report, sample_graph

build = content_module().build


def test_portada_con_caso_y_marca() -> None:
    c = build(report())
    assert c.title == "Informe: Caso fraude"
    labels = dict(c.cover)
    assert labels["Finalidad"] == "Investigar un fraude"
    assert labels["Base jurídica"] == "Interés legítimo"
    assert labels["Revisión"] == "2027-06-01"
    assert labels["Grafo"] == "Grafo 1"
    assert labels["Alcance"] == "Grafo completo"
    assert labels["Autor"] == "ana"
    assert c.mark == "CONFIDENCIAL"
    assert "Caso fraude" in c.footer and "2026-12-19" in c.footer


def test_marcas_e_idioma() -> None:
    assert build(report(classification="internal")).mark == "USO INTERNO"
    assert build(report(classification="none")).mark == ""
    en = build(report(lang="en", classification="internal", scope="selection"))
    assert en.mark == "INTERNAL USE"
    assert en.title == "Report: Caso fraude"
    assert dict(en.cover)["Scope"] == "Selection"


def test_resumen_y_tabla_por_tipo() -> None:
    c = build(report())
    assert c.summary == [("Dirección IPv4", 2), ("Dominio", 1)]
    assert (c.n_entities, c.n_links) == (3, 1)
    [ips, doms] = c.groups
    assert ips.name == "Dirección IPv4" and [r.value for r in ips.rows] == [
        "10.0.0.1",
        "93.184.216.34",
    ]
    [dom] = doms.rows
    assert dom.properties == "ns: a.ns, b.ns; registrar: ACME"  # sin fqdn: ya es el valor
    assert (dom.weight, dom.bookmark) == ("4", "rojo")
    assert ips.rows[1].properties == "asn: 15133"  # sin address
    assert doms.show_weight and not ips.show_weight  # todo 0: la columna sobra


def test_notas_marcadores_y_procedencia() -> None:
    c = build(report())
    assert c.notes == [("ejemplo.com", "Dominio principal ñ")]
    assert c.bookmarks == [("ejemplo.com", "rojo")]
    [p] = c.provenance
    assert p.entity == "ejemplo.com"
    assert p.source == "DNS"
    assert p.transform == "core.dns.domain_to_ipv4 1.0.0"
    assert p.when == "18/12/2026 10:00 UTC" and p.who == "ana"
    assert p.url == "https://dns.example/q?name=ejemplo.com"
    assert p.sha256 == "ab" * 32


def test_texto_limpio_y_recortado() -> None:
    g = sample_graph([ent("x", "rastro.Phrase", "a\x00b" + "z" * 3000, note="n\x1bo")])
    c = build(report(graph=g))
    [grp] = c.groups
    assert grp.name == "rastro.Phrase"  # sin definición, el id del tipo
    v = grp.rows[0].value
    assert "\x00" not in v and v.startswith("ab") and len(v) == 2000 and v.endswith("…")
    assert c.notes == [(v, "no")]


def test_sin_imagen_ni_notas() -> None:
    g = sample_graph([ent("x", "rastro.Phrase", "solo")])
    c = build(report(graph=g, image_png=None))
    assert c.image is None and c.notes == [] and c.bookmarks == [] and c.provenance == []


def test_fechas_legibles_y_lo_raro_tal_cual() -> None:
    c = build(report(generated_at="2026-12-19T20:09:31.130945+00:00"))
    assert dict(c.cover)["Generado"] == "19/12/2026 20:09 UTC"
    en = build(report(lang="en", generated_at="2026-12-19T20:09:31+00:00"))
    assert dict(en.cover)["Generated"] == "2026-12-19 20:09 UTC"
    raro = build(report(generated_at="ayer por la tarde"))
    assert dict(raro.cover)["Generado"] == "ayer por la tarde"


def test_anexo_de_procedencia_con_la_forma_real_del_motor() -> None:
    """El motor guarda en cada entidad la lista de REGISTROS (dicts con `id`), no ids."""
    from rastro_sdk.formats import ExportGraph

    g = sample_graph()
    ents = [
        {**e, "provenance": [g.provenance[p] if isinstance(p, str) else p for p in e["provenance"]]}
        for e in g.entities
    ]
    assert isinstance(next(e for e in ents if e["provenance"])["provenance"][0], dict)
    real = ExportGraph(**{**g.__dict__, "entities": ents})
    [p] = build(report(graph=real)).provenance
    assert p.entity == "ejemplo.com" and p.source == "DNS"
    assert p.transform == "core.dns.domain_to_ipv4 1.0.0"
    assert p.sha256 == "ab" * 32
