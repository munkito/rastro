"""Adversarial (caja negra) de la lectura de respuestas XML TRX (F6-18): XML hostil, límites y
codificaciones. Lo que el requisito marca como fallo termina en job `error` con texto seguro."""

import time
from typing import Any

import httpx
import pytest

from tests.conftest import Client
from tests.f6_e4_adv_support import (
    MIB,
    TOKEN,
    blob,
    doc,
    ent,
    exception_doc,
    go,
    go_graph,
    safe_error,
    trx_ready,
    trx_remote,
    ui,
)

OK_BODY = doc(ent("ok"))


def values(entities: list[dict[str, Any]]) -> set[str]:
    return {str(e["value"]) for e in entities}


async def run_body(
    admin: Client, body: Any, value: str = "x1.example.com", setup: bool = True, **kw: Any
) -> Any:
    if setup:
        await trx_ready(admin)
    with trx_remote() as mock:
        return await go(admin, mock, body, value=value, **kw)


# ---------- DTD, entidades y referencias externas: deben fallar ----------

LOL = (
    b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
    + b"".join(
        b'<!ENTITY lol%d "%s">' % (i + 1, b"&lol%d;" % i * 10 if i else b"&lol;" * 10)
        for i in range(0, 9)
    )
    + b"]><MaltegoMessage><MaltegoTransformResponseMessage><Entities><Entity Type="
    b'"maltego.Phrase"><Value>&lol9;</Value></Entity></Entities></MaltegoTransformResponseMessage>'
    b"</MaltegoMessage>"
)

HOSTILE_FAIL = {
    "billion_laughs": LOL,
    "doctype_vacio": b"<!DOCTYPE x>" + OK_BODY,
    "doctype_con_sistema": b'<!DOCTYPE x SYSTEM "http://169.254.169.254/x.dtd">' + OK_BODY,
    "doctype_con_subconjunto": b"<!DOCTYPE x [<!ELEMENT x ANY>]>" + OK_BODY,
    "entidad_externa_fichero": (
        b'<!DOCTYPE x [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities><Entity Type="
        b'"maltego.Phrase"><Value>&xxe;</Value></Entity></Entities>'
        b"</MaltegoTransformResponseMessage></MaltegoMessage>"
    ),
    "entidad_externa_http": (
        b'<!DOCTYPE x [<!ENTITY xxe SYSTEM "http://10.0.0.1/secreto">]>'
        b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities><Entity Type="
        b'"maltego.Phrase"><Value>&xxe;</Value></Entity></Entities>'
        b"</MaltegoTransformResponseMessage></MaltegoMessage>"
    ),
    "entidad_parametro": (
        b'<!DOCTYPE x [<!ENTITY % p SYSTEM "http://10.0.0.1/p.dtd">%p;]>' + OK_BODY
    ),
    "entidad_interna_simple": b'<!DOCTYPE x [<!ENTITY a "b">]>' + OK_BODY,
    "doctype_tras_declaracion_xml": (
        b'<?xml version="1.0" encoding="UTF-8"?><!DOCTYPE a [<!ENTITY e "x">]>' + OK_BODY
    ),
}


@pytest.mark.parametrize("name", list(HOSTILE_FAIL))
async def test_xml_con_dtd_o_entidades_falla_sin_efectos(admin: Client, name: str) -> None:
    t0 = time.monotonic()
    status, job, run = await run_body(admin, HOSTILE_FAIL[name])
    assert time.monotonic() - t0 < 20, "el análisis tardó demasiado: ¿expansión de entidades?"
    assert status != "done"
    safe_error(job)
    out = blob(job, run)
    assert "root:x:" not in out and "lollol" not in out


async def test_entidad_externa_no_provoca_peticiones_extra(admin: Client) -> None:
    await trx_ready(admin)
    with trx_remote() as mock:
        spy = mock.route(host="10.0.0.1").mock(return_value=httpx.Response(200, text="SECRETO"))
        _, job, _ = await go(
            admin, mock, HOSTILE_FAIL["entidad_externa_http"], value="x2.example.com"
        )
        assert not spy.called
    safe_error(job)


async def test_xinclude_no_se_procesa_ni_lee_ficheros(admin: Client) -> None:
    body = (
        b"<MaltegoMessage xmlns:xi='http://www.w3.org/2001/XInclude'>"
        b"<MaltegoTransformResponseMessage><Entities><Entity Type='maltego.Phrase'>"
        b"<Value>a<xi:include parse='text' href='file:///etc/passwd'/></Value></Entity></Entities>"
        b"</MaltegoTransformResponseMessage></MaltegoMessage>"
    )
    await trx_ready(admin)
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="xi.example.com")
    assert job["status"] in ("done", "error")
    assert "root:" not in blob(job, [str(e["value"]) for e in ents])


# ---------- XML mal formado, vacío, no TRX ----------

MALFORMED = {
    "vacio": b"",
    "solo_espacios": b"   \n ",
    "texto": b"hola",
    "html": b"<html><body>500</body></html>",
    "json": b'{"entities": []}',
    "sin_cerrar": b"<MaltegoMessage><MaltegoTransformResponseMessage>",
    "cierre_cruzado": b"<MaltegoMessage><a></MaltegoMessage></a>",
    "dos_raices": OK_BODY + OK_BODY,
    "basura_final": OK_BODY + b"<x",
    "raiz_ajena": b"<Otra><MaltegoTransformResponseMessage/></Otra>",
    "sin_mensaje_hijo": b"<MaltegoMessage/>",
    "mensaje_hijo_desconocido": b"<MaltegoMessage><Raro/></MaltegoMessage>",
    "mayusculas_en_raiz": OK_BODY.replace(b"MaltegoMessage", b"MALTEGOMESSAGE"),
    "minusculas_en_raiz": OK_BODY.replace(b"MaltegoMessage", b"maltegomessage"),
    "atributo_sin_comillas": b"<MaltegoMessage a=1/>",
    "nul_por_referencia_dec": doc(ent("a&#0;b")).replace(b"&amp;", b"&"),
    "utf8_invalido": b"<MaltegoMessage>\xff\xfe\xc3(</MaltegoMessage>",
    "utf8_invalido_en_valor": OK_BODY.replace(b"ok", b"o\xc3\x28"),
    "byte_nulo_literal": OK_BODY.replace(b"ok", b"o\x00k"),
}


@pytest.mark.parametrize("name", list(MALFORMED))
async def test_respuesta_malformada_o_no_trx_hace_fallar_el_job(admin: Client, name: str) -> None:
    status, job, _ = await run_body(admin, MALFORMED[name])
    assert status != "done"
    safe_error(job)


@pytest.mark.parametrize(
    "ref", ["&#0;", "&#x0;", "&#1;", "&#x1F;", "&#xFFFE;", "&#xD800;", "&#x110000;"]
)
async def test_referencias_a_caracteres_no_validos_xml_fallan(admin: Client, ref: str) -> None:
    body = OK_BODY.replace(b"ok", f"a{ref}b".encode())
    _, job, _ = await run_body(admin, body, value="x3.example.com")
    safe_error(job)


@pytest.mark.parametrize("ctl", ["\x01", "\x08", "\x0b", "\x1f"])
async def test_caracteres_de_control_literales_fallan(admin: Client, ctl: str) -> None:
    body = OK_BODY.replace(b"ok", f"a{ctl}b".encode())
    _, job, _ = await run_body(admin, body, value="x4.example.com")
    safe_error(job)


# ---------- mensaje de excepción y FatalError ----------


async def test_mensaje_de_excepcion_trx_falla_con_su_texto(admin: Client) -> None:
    _, job, _ = await run_body(
        admin, exception_doc("el servidor se rompió"), value="x5.example.com"
    )
    assert job["status"] == "error" and "el servidor se rompió" in job["error"]
    assert len(job["error"]) <= 500 and job["results"] == 0


async def test_excepcion_sin_texto_o_vacia_falla_igualmente(admin: Client) -> None:
    for i, body in enumerate(
        [
            b"<MaltegoMessage><MaltegoTransformExceptionMessage/></MaltegoMessage>",
            b"<MaltegoMessage><MaltegoTransformExceptionMessage><Exceptions/>"
            b"</MaltegoTransformExceptionMessage></MaltegoMessage>",
            exception_doc(""),
        ]
    ):
        _, job, _ = await run_body(admin, body, value=f"x6{i}.example.com", setup=i == 0)
        assert job["status"] == "error" and job["results"] == 0
        assert job["error"]


async def test_excepcion_larga_se_recorta_a_500_y_no_filtra_el_token(admin: Client) -> None:
    text = f"fallo {TOKEN} " + "z" * 3000
    _, job, run = await run_body(admin, exception_doc(text), value="x7.example.com")
    assert job["status"] == "error" and len(job["error"]) <= 500
    assert TOKEN not in blob(job, run)


async def test_fatalerror_falla_y_descarta_las_entidades(admin: Client) -> None:
    await trx_ready(admin)
    body = doc(ent("no-debe-entrar"), msgs=(ui("FatalError", "mal asunto"),))
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="x8.example.com")
    assert job["status"] == "error" and "mal asunto" in job["error"]
    assert "no-debe-entrar" not in values(ents)


async def test_fatalerror_en_minusculas_o_tipo_raro_no_rompe(admin: Client) -> None:
    for i, kind in enumerate(["fatalerror", "FATALERROR", "Fatal", "", "Inform "]):
        _, job, _ = await run_body(
            admin, doc(ent("a"), msgs=(ui(kind, "t"),)), value=f"x9{i}.example.com", setup=i == 0
        )
        assert job["status"] in ("done", "error")


async def test_partialerror_no_hace_fallar_y_conserva_entidades(admin: Client) -> None:
    await trx_ready(admin)
    body = doc(
        ent("parcial"), msgs=(ui("PartialError", "una consulta falló"), ui("Inform", "hola"))
    )
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="x10.example.com")
    assert job["status"] == "done" and job["results"] == 1
    assert "parcial" in values(ents)


# ---------- tamaño y profundidad ----------


def padded(n: int) -> bytes:
    """Documento válido de exactamente `n` bytes (relleno de espacios tras la raíz)."""
    assert n >= len(OK_BODY)
    return OK_BODY + b" " * (n - len(OK_BODY))


async def test_5_mib_exactos_se_aceptan(admin: Client) -> None:
    status, job, _ = await run_body(admin, padded(5 * MIB), value="s1.example.com")
    assert status == "done" and job["results"] == 1, job


async def test_5_mib_mas_un_byte_se_rechaza(admin: Client) -> None:
    status, job, _ = await run_body(admin, padded(5 * MIB + 1), value="s2.example.com")
    assert status != "done"
    safe_error(job)


async def test_cuerpo_gigante_de_20_mib_se_rechaza_sin_agotar_memoria(admin: Client) -> None:
    status, job, _ = await run_body(admin, padded(20 * MIB), value="s3.example.com")
    assert status != "done"
    safe_error(job)


def nested(depth: int) -> bytes:
    """Documento TRX cuya profundidad total es `depth` (raíz = nivel 1); el anidado va en
    `DisplayInformation`, que se ignora."""
    base = 5  # MaltegoMessage > Response > Entities > Entity > DisplayInformation
    assert depth >= base
    inner = "<d>" * (depth - base) + "x" + "</d>" * (depth - base)
    return doc(ent("prof", extra=f"<DisplayInformation>{inner}</DisplayInformation>"))


@pytest.mark.parametrize("depth", [5, 31, 32])
async def test_profundidad_hasta_32_se_acepta(admin: Client, depth: int) -> None:
    status, job, _ = await run_body(admin, nested(depth), value=f"p{depth}.example.com")
    assert status == "done" and job["results"] == 1, (depth, job)


@pytest.mark.parametrize("depth", [33, 34, 100, 1000, 5000])
async def test_profundidad_de_33_o_mas_falla_sin_recursion_ni_500(
    admin: Client, depth: int
) -> None:
    status, job, _ = await run_body(admin, nested(depth), value=f"q{depth}.example.com")
    assert status != "done"
    safe_error(job)
    assert "recursion" not in job["error"].lower()


# ---------- explosión sin DTD: repetidos y valores enormes ----------


async def test_cientos_de_miles_de_elementos_repetidos_no_cuelgan_el_worker(admin: Client) -> None:
    await trx_ready(admin)
    many = b"<Entity Type='maltego.Phrase'><Value>v</Value></Entity>" * 90_000
    body = (
        b"<MaltegoMessage><MaltegoTransformResponseMessage><Entities>"
        + many
        + b"</Entities></MaltegoTransformResponseMessage></MaltegoMessage>"
    )
    t0 = time.monotonic()
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="r1.example.com", limit=12)
    assert time.monotonic() - t0 < 60
    assert job["status"] in ("done", "error")
    if job["status"] == "done":
        assert job["results"] <= 12 and len(values(ents)) <= 13


async def test_atributo_y_valor_enormes_no_rompen(admin: Client) -> None:
    big = "A" * (3 * MIB)
    body = doc(ent("x" * 100, fields={"k": big}), ent(big))
    status, job, _ = await run_body(admin, body, value="r2.example.com")
    assert status in ("done", "error")
    if job["status"] == "error":
        assert len(job["error"]) <= 500
    else:
        assert job["results"] <= 2


async def test_nombre_de_campo_y_de_tipo_larguisimos_no_rompen(admin: Client) -> None:
    body = doc(ent("a", type_="maltego." + "T" * 100_000, fields={"F" * 100_000: "v"}))
    status, job, _ = await run_body(admin, body, value="r3.example.com")
    assert status in ("done", "error")
    if job["status"] == "error":
        assert len(job["error"]) <= 500


async def test_miles_de_mensajes_de_interfaz_no_rompen_ni_inundan(admin: Client) -> None:
    await trx_ready(admin)
    msgs = tuple(ui("Inform", f"m{i}") for i in range(5000)) + (ui("PartialError", "p"),) * 500
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, doc(ent("ok"), msgs=msgs), value="r4.example.com")
    assert job["status"] == "done" and "ok" in values(ents)


# ---------- sintaxis válida pero rara ----------


async def test_cdata_se_lee_como_texto_del_valor(admin: Client) -> None:
    body = OK_BODY.replace(b"<Value>ok</Value>", b"<Value><![CDATA[<b>a&b]]></Value>")
    await trx_ready(admin)
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="c1.example.com")
    assert job["status"] == "done" and "<b>a&b" in values(ents)


async def test_comentario_dentro_del_valor_no_corta_ni_inyecta(admin: Client) -> None:
    body = OK_BODY.replace(b"<Value>ok</Value>", b"<Value>a<!-- --></Value><!-- <Entity/> -->")
    await trx_ready(admin)
    with trx_remote() as mock:
        job, ents = await go_graph(admin, mock, body, value="c2.example.com")
    assert job["status"] == "done" and job["results"] == 1
    assert values(ents) >= {"a"}


@pytest.mark.parametrize(
    "pre",
    [
        b"<?xml-stylesheet href='x'?>",
        b"<?php echo 1 ?>",
        b"<?xml version='1.0'?>\n",
        b"\xef\xbb\xbf",
    ],
    ids=["pi_estilo", "pi_php", "declaracion_con_salto", "bom_utf8"],
)
async def test_instrucciones_de_proceso_y_bom_no_rompen(admin: Client, pre: bytes) -> None:
    status, job, _ = await run_body(admin, pre + OK_BODY, value="c3.example.com")
    assert status in ("done", "error")
    if job["status"] == "error":
        safe_error(job)


@pytest.mark.parametrize(
    "ns",
    [b' xmlns="urn:x"', b' xmlns:m="urn:x"', b' xmlns="http://www.w3.org/1999/xhtml"'],
)
async def test_espacios_de_nombres_no_rompen(admin: Client, ns: bytes) -> None:
    body = OK_BODY.replace(b"<MaltegoMessage>", b"<MaltegoMessage" + ns + b">")
    status, job, _ = await run_body(admin, body, value="c4.example.com")
    assert status in ("done", "error")
    if job["status"] == "error":
        safe_error(job)


@pytest.mark.parametrize(
    "raw",
    [
        '<?xml version="1.0" encoding="UTF-16"?>'.encode("utf-16"),
        ('<?xml version="1.0" encoding="UTF-16"?>' + OK_BODY.decode()).encode("utf-16"),
        OK_BODY.decode().encode("utf-16-le"),
        ('<?xml version="1.0" encoding="UTF-16"?>' + OK_BODY.decode()).encode("utf-8"),
        ('<?xml version="1.0" encoding="UTF-8"?>' + OK_BODY.decode()).encode("utf-16"),
        ('<?xml version="1.0" encoding="ISO-8859-1"?>' + OK_BODY.decode())
        .replace("ok", "é")
        .encode("latin-1"),
        ('<?xml version="1.0" encoding="UTF-8"?>' + OK_BODY.decode())
        .replace("ok", "é")
        .encode("latin-1"),
        ('<?xml version="1.0" encoding="NOEXISTE"?>' + OK_BODY.decode()).encode(),
    ],
    ids=[
        "u16_vacio",
        "u16_decl_ok",
        "u16le_sin_bom",
        "decl_u16_bytes_u8",
        "decl_u8_bytes_u16",
        "latin1_ok",
        "decl_u8_bytes_latin1",
        "codif_inexistente",
    ],
)
async def test_codificaciones_y_declaraciones_incoherentes_no_rompen(
    admin: Client, raw: bytes
) -> None:
    status, job, _ = await run_body(admin, raw, value="c5.example.com")
    assert status in ("done", "error")
    if job["status"] == "error":
        safe_error(job)
    else:
        assert job["results"] <= 1


async def test_bytes_latin1_declarados_utf8_son_utf8_invalido(admin: Client) -> None:
    raw = (
        ('<?xml version="1.0" encoding="UTF-8"?>' + OK_BODY.decode())
        .replace("ok", "é")
        .encode("latin-1")
    )
    status, job, _ = await run_body(admin, raw, value="c6.example.com")
    assert status != "done"
    safe_error(job)


@pytest.mark.parametrize(
    "ctype", ["text/xml", "application/xml", "text/xml; charset=utf-8", "text/plain", ""]
)
async def test_el_content_type_de_la_respuesta_no_cambia_el_resultado(
    admin: Client, ctype: str
) -> None:
    headers = {"content-type": ctype} if ctype else {}
    resp = httpx.Response(200, content=OK_BODY, headers=headers)
    status, job, _ = await run_body(admin, resp, value="c7.example.com")
    assert status == "done" and job["results"] == 1
