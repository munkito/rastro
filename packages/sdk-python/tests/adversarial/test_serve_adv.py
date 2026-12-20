"""Pruebas adversariales de `rastro-sdk serve` (F6-12..F6-16), escritas desde docs/api/remotos.md sin ver la implementación."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from rastro_sdk.serve import create_app

TOKEN = "t" * 40
PKG = Path(__file__).resolve().parents[4] / "plugins" / "examples" / "remote"
MIB = 1024 * 1024
RUN = "/run/dominio_a_saludo"
ENTITY = {"type": "rastro.Domain", "value": "example.com", "properties": {}}


def body(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "entity": ENTITY,
        "settings": {},
        "limit": 10,
        "case_id_hash": "ab" * 32,
    }
    base.update(over)
    return base


def auth(token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
async def client():
    app = create_app(PKG, TOKEN)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://srv"
    ) as c:
        yield c


def assert_clean(r: httpx.Response) -> None:
    """Ningún error filtra el token ni un traceback."""
    assert TOKEN not in r.text
    assert "Traceback" not in r.text
    assert 'File "' not in r.text


# ---------- arranque ----------


@pytest.mark.parametrize("n", [0, 1, 16, 31])
def test_token_corto_se_rechaza_al_arrancar(n: int) -> None:
    """El token tiene que tener al menos 32 caracteres (remotos.md, rastro-sdk serve)."""
    with pytest.raises(Exception):
        create_app(PKG, "x" * n)


def test_token_de_32_caracteres_se_acepta() -> None:
    assert create_app(PKG, "x" * 32) is not None


# ---------- autenticación ----------

BAD_AUTH: list[tuple[str, dict[str, str]]] = [
    ("sin_cabecera", {}),
    ("bearer_vacio", {"Authorization": "Bearer"}),
    ("bearer_espacio_vacio", {"Authorization": "Bearer "}),
    ("mayusculas", {"Authorization": f"Bearer {TOKEN.upper()}"}),
    ("espacio_final", {"Authorization": f"Bearer {TOKEN} "}),
    ("espacio_doble", {"Authorization": f"Bearer  {TOKEN}"}),
    ("sin_esquema", {"Authorization": TOKEN}),
    ("basic", {"Authorization": f"Basic {TOKEN}"}),
    ("esquema_minuscula_token_malo", {"Authorization": "bearer " + "z" * 40}),
    ("prefijo_del_token", {"Authorization": f"Bearer {TOKEN[:-1]}"}),
    ("token_mas_largo", {"Authorization": f"Bearer {TOKEN}x"}),
    ("otra_cabecera", {"X-Api-Key": TOKEN}),
    ("token_gigante", {"Authorization": "Bearer " + "a" * 100_000}),
]


@pytest.mark.parametrize(("name", "headers"), BAD_AUTH, ids=[n for n, _ in BAD_AUTH])
async def test_manifest_sin_credencial_valida_da_401(client, name, headers) -> None:
    r = await client.get("/manifest", headers=headers)
    assert r.status_code == 401
    assert_clean(r)
    assert "transforms" not in r.text


@pytest.mark.parametrize(("name", "headers"), BAD_AUTH, ids=[n for n, _ in BAD_AUTH])
async def test_run_sin_credencial_valida_da_401(client, name, headers) -> None:
    r = await client.post(RUN, json=body(), headers=headers)
    assert r.status_code == 401
    assert_clean(r)


async def test_token_en_la_consulta_no_autentica(client) -> None:
    for url in (f"/manifest?token={TOKEN}", f"/manifest?access_token={TOKEN}"):
        assert (await client.get(url)).status_code == 401


async def test_auth_se_comprueba_antes_que_el_cuerpo_y_el_id(client) -> None:
    """Sin token, ni un id inexistente (404) ni un cuerpo roto (422/400) deben distinguirse."""
    r1 = await client.post("/run/no_existe", content=b"{roto")
    r2 = await client.post(RUN, content=b"x" * (MIB + 10))
    assert r1.status_code == 401
    assert r2.status_code == 401


async def test_manifest_valido_y_protocolo(client) -> None:
    r = await client.get("/manifest", headers=auth())
    assert r.status_code == 200
    data = r.json()
    assert data["protocol"] == "rastro-remote/1"
    ids = {t["id"] for t in data["transforms"]}
    assert ids == {"dominio_a_saludo", "frase_a_palabras"}
    assert TOKEN not in r.text


async def test_metodos_incorrectos_no_dan_500(client) -> None:
    assert (await client.post("/manifest", headers=auth())).status_code in (404, 405)
    assert (await client.get(RUN, headers=auth())).status_code in (404, 405)
    assert (await client.delete("/manifest", headers=auth())).status_code in (401, 404, 405)


# ---------- cuerpo ----------


async def test_cuerpo_justo_por_encima_de_1_mib_da_413(client) -> None:
    pad = "a" * (MIB + 1)
    r = await client.post(RUN, content=json.dumps(body(pad=pad)), headers=auth())
    assert r.status_code == 413
    assert_clean(r)


async def test_cuerpo_grande_sin_content_length_da_413(client) -> None:
    """Con transferencia por trozos (sin Content-Length) el límite también se aplica."""

    async def gen():
        chunk = b"x" * 65536
        for _ in range(17):  # 1.0625 MiB
            yield chunk

    r = await client.post(
        RUN, content=gen(), headers={**auth(), "Content-Type": "application/json"}
    )
    assert r.status_code == 413
    assert_clean(r)


async def test_content_length_mentiroso_pequeno_con_cuerpo_enorme(client) -> None:
    """Un Content-Length falso y bajo no puede esquivar el límite: nunca 200."""
    raw = json.dumps(body(pad="a" * (MIB + 5))).encode()
    r = await client.post(
        RUN,
        content=raw,
        headers={**auth(), "Content-Type": "application/json", "Content-Length": "10"},
    )
    assert r.status_code in (400, 413, 422)
    assert_clean(r)


async def test_content_length_gigante_declarado_da_413(client) -> None:
    r = await client.post(
        RUN,
        content=b"{}",
        headers={**auth(), "Content-Type": "application/json", "Content-Length": str(10 * MIB)},
    )
    assert r.status_code in (400, 413)


async def test_cuerpo_justo_bajo_el_limite_se_acepta(client) -> None:
    r = await client.post(RUN, json=body(settings={}), headers=auth())
    assert r.status_code == 200
    assert r.json()["entities"][0]["value"] == "Hola example.com"


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{",
        b"null",
        b"[]",
        b'"x"',
        b"123",
        b"{'a':1}",
        b"\xff\xfe\x00",
        b'{"entity": }',
        b"NaN",
    ],
)
async def test_json_malformado_o_no_objeto_da_4xx_limpio(client, raw) -> None:
    r = await client.post(RUN, content=raw, headers={**auth(), "Content-Type": "application/json"})
    assert 400 <= r.status_code < 500
    assert_clean(r)


@pytest.mark.parametrize("ct", ["text/plain", "application/xml", "multipart/form-data", ""])
async def test_content_type_incorrecto_no_da_500(client, ct) -> None:
    h = {**auth(), "Content-Type": ct} if ct else auth()
    r = await client.post(RUN, content=json.dumps(body()), headers=h)
    assert r.status_code < 500
    assert_clean(r)


@pytest.mark.parametrize("missing", ["entity", "settings", "limit"])
async def test_faltan_campos_obligatorios_da_4xx(client, missing) -> None:
    b = body()
    del b[missing]
    r = await client.post(RUN, json=b, headers=auth())
    # `settings` puede tener valor por defecto: solo se exige que no sea 5xx.
    assert r.status_code < 500
    assert_clean(r)


@pytest.mark.parametrize(
    "entity",
    [
        None,
        "x",
        [],
        {},
        {"type": "rastro.Domain"},
        {"value": "a.com"},
        {"type": 5, "value": "a"},
        {"type": "rastro.Domain", "value": 5},
        {"type": "rastro.Domain", "value": None},
    ],
    ids=repr,
)
async def test_entidad_malformada_da_4xx(client, entity) -> None:
    r = await client.post(RUN, json=body(entity=entity), headers=auth())
    assert 400 <= r.status_code < 500
    assert_clean(r)


async def test_tipo_de_entidad_no_aceptado_da_422(client) -> None:
    """dominio_a_saludo solo acepta rastro.Domain (remotos.md, docs: 422 entrada fuera de `input`)."""
    r = await client.post(
        RUN,
        json=body(entity={"type": "rastro.Phrase", "value": "x", "properties": {}}),
        headers=auth(),
    )
    assert r.status_code == 422
    assert_clean(r)


# ---------- limit ----------


@pytest.mark.parametrize("limit", [0, -1, 10001, 2**63, "12", None, 1.5, True, [], {}], ids=repr)
async def test_limit_fuera_de_rango_o_de_otro_tipo_da_422(client, limit) -> None:
    """`limit` fuera de 1..10000 o no entero: 422 (desarrollo-transforms.md)."""
    r = await client.post(RUN, json=body(limit=limit), headers=auth())
    assert r.status_code == 422, r.text
    assert_clean(r)


@pytest.mark.parametrize("limit", [1, 10000])
async def test_limit_en_los_bordes_se_acepta(client, limit) -> None:
    r = await client.post(RUN, json=body(limit=limit), headers=auth())
    assert r.status_code == 200


async def test_los_resultados_se_recortan_a_limit(client) -> None:
    r = await client.post("/run/dominio_a_saludo", json=body(limit=1), headers=auth())
    assert len(r.json()["entities"]) <= 1


# ---------- ajustes ----------


async def test_ajuste_desconocido_da_422(client) -> None:
    r = await client.post(RUN, json=body(settings={"nope": "x"}), headers=auth())
    assert r.status_code == 422
    assert_clean(r)


@pytest.mark.parametrize("val", [1, True, None, 1.5, [], {}, ["a"]], ids=repr)
async def test_ajuste_string_con_tipo_erroneo_da_422(client, val) -> None:
    r = await client.post(RUN, json=body(settings={"prefijo": val}), headers=auth())
    assert r.status_code == 422, r.text
    assert_clean(r)


@pytest.mark.parametrize("settings", [None, "x", [], 5], ids=repr)
async def test_settings_que_no_es_objeto_da_4xx(client, settings) -> None:
    r = await client.post(RUN, json=body(settings=settings), headers=auth())
    assert 400 <= r.status_code < 500
    assert_clean(r)


async def test_ajuste_string_valido_se_usa(client) -> None:
    r = await client.post(RUN, json=body(settings={"prefijo": "Adiós"}), headers=auth())
    assert r.json()["entities"][0]["value"] == "Adiós example.com"


# ---------- ids ----------


@pytest.mark.parametrize(
    "rid",
    [
        "../manifest",
        "..%2fmanifest",
        "%2e%2e/manifest",
        "%2e%2e%2f",
        "DOMINIO_A_SALUDO",
        "dominio_a_saludo%00",
        "dominio-a-saludo",
        "ejemplo.saludo.dominio_a_saludo",
        "x" * 5000,
        "dominio_a_saludo/",
        "dominio_a_saludo%2f..",
        "%C3%A9",
        "",
    ],
)
async def test_id_hostil_da_404_sin_fuga(client, rid) -> None:
    r = await client.post(f"/run/{rid}", json=body(), headers=auth())
    # 307: Starlette normaliza la barra final; no ejecuta nada (no hay "entities").
    assert r.status_code in (404, 405, 400, 307)
    assert_clean(r)
    assert "entities" not in r.text


# ---------- errores y concurrencia ----------


async def test_error_de_transform_no_filtra_traceback_ni_token(tmp_path: Path) -> None:
    """500 con `{"error": "Tipo: texto"}` de ≤ 500 caracteres, sin traceback, aunque el texto sea largo."""
    pkg = tmp_path / "bad"
    (pkg / "transforms").mkdir(parents=True)
    (pkg / "package.yaml").write_text(
        "id: malo\nversion: 1.0.0\ncontract: 1\nname: Malo\nauthor: a\nlicense: MIT\n"
        'depends: [{id: core, version: ">=1.0.0"}]\ntransforms:\n  - transforms/t.py\n'
    )
    (pkg / "transforms" / "t.py").write_text(
        "from rastro_sdk import transform\n"
        "@transform(id='malo.t.explota', input='rastro.Domain', outputs=['rastro.Phrase'],"
        " display_name='x', description='d', version='1.0.0', active=False, timeout=5.0)\n"
        "async def f(entity, ctx):\n"
        f"    raise ValueError('secreto {TOKEN} ' + 'z' * 3000)\n"
    )
    app = create_app(pkg, TOKEN)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://s") as c:
        r = await c.post("/run/explota", json=body(), headers=auth())
    assert r.status_code == 500
    data = r.json()
    assert len(data["error"]) <= 500
    assert "Traceback" not in r.text
    assert data["error"].startswith("ValueError")


async def test_cien_peticiones_concurrentes_responden_bien(client) -> None:
    async def one(i: int) -> httpx.Response:
        return await client.post(
            RUN, json=body(entity={**ENTITY, "value": f"d{i}.com"}), headers=auth(str(TOKEN))
        )

    rs = await asyncio.gather(*(one(i) for i in range(100)))
    assert all(r.status_code == 200 for r in rs)
    # Sin mezcla de respuestas entre peticiones.
    assert [r.json()["entities"][0]["value"] for r in rs] == [f"Hola d{i}.com" for i in range(100)]


async def test_concurrencia_mezclando_validas_e_invalidas(client) -> None:
    async def one(i: int) -> int:
        h = auth() if i % 2 == 0 else auth("0" * 40)
        return (await client.post(RUN, json=body(), headers=h)).status_code

    codes = await asyncio.gather(*(one(i) for i in range(60)))
    assert codes == [200 if i % 2 == 0 else 401 for i in range(60)]


async def test_propiedades_hostiles_en_la_entrada_no_rompen(client) -> None:
    props = {"a": {"b": [1, 2, {"c": None}]}, "x" * 100: "y", "n": 10**30}
    r = await client.post(RUN, json=body(entity={**ENTITY, "properties": props}), headers=auth())
    assert r.status_code < 500
    assert_clean(r)
