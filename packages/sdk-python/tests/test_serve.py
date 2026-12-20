"""`rastro-sdk serve`: autenticación, manifiesto y ejecución (docs/api/remotos.md)."""

import json
from pathlib import Path

import pytest
from serve_helpers import AUTH, MODULE, TOKEN, client_for, make_package, run_body

from rastro_sdk.serve import ServeError, create_app


@pytest.fixture
def pkg(tmp_path: Path) -> Path:
    return make_package(tmp_path / "demo")


async def test_sin_token_o_con_token_malo_da_401(pkg: Path) -> None:
    async with client_for(pkg) as c:
        for headers in (
            {},
            {"Authorization": "Bearer " + "x" * 40},
            {"Authorization": "Bearer"},
            {"Authorization": f"Basic {TOKEN}"},
            {"Authorization": f"Bearer {TOKEN}x"},
        ):
            assert (await c.get("/manifest", headers=headers)).status_code == 401
            r = await c.post("/run/eco", headers=headers, json=run_body())
            assert r.status_code == 401
            assert "error" in r.json()


async def test_401_antes_que_404(pkg: Path) -> None:
    async with client_for(pkg) as c:
        assert (await c.post("/run/no_existe", json=run_body())).status_code == 401


def test_token_corto_no_arranca(pkg: Path) -> None:
    with pytest.raises(ServeError, match="32"):
        create_app(pkg, "corto")


async def test_forma_del_manifiesto(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.get("/manifest", headers=AUTH)
    assert r.status_code == 200
    m = r.json()
    assert m["protocol"] == "rastro-remote/1"
    assert m["server"] == {"name": "demo", "version": "3.1.0"}
    by_id = {t["id"]: t for t in m["transforms"]}
    assert set(by_id) == {"eco", "rompe", "lento", "interno", "malo", "muchos"}
    eco = by_id["eco"]
    assert eco == {
        "id": "eco",
        "display_name": "Eco",
        "description": "Repite",
        "input": ["rastro.Domain"],
        "outputs": ["rastro.Phrase"],
        "version": "1.2.0",
        "active": False,
        "personal_data": False,
        "settings": {
            "prefijo": {"type": "string", "default": "Hola"},
            "veces": {"type": "int", "default": 2},
            "umbral": {"type": "float"},
            "fuerte": {"type": "bool", "default": False},
        },
        "timeout": 30.0,
    }
    assert by_id["rompe"]["active"] is True
    assert by_id["rompe"]["personal_data"] is True
    assert by_id["rompe"]["input"] == ["rastro.Domain", "rastro.Phrase"]
    assert by_id["muchos"]["timeout"] == 60.0  # tope del protocolo


async def test_ejecucion_con_ajustes_por_defecto(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, json=run_body())
    assert r.status_code == 200
    data = r.json()
    assert data["entities"] == [
        {
            "type": "rastro.Phrase",
            "value": f"Hola example.com {i}",
            "properties": {},
            "link_label": "eco",
        }
        for i in range(2)
    ]
    assert data["messages"] == [{"level": "info", "text": "eco"}]


async def test_ajustes_se_mezclan_con_los_defecto(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, json=run_body(settings={"prefijo": "Adiós"}))
        r2 = await c.post("/run/eco", headers=AUTH, json=run_body(settings={"veces": 3}))
        r3 = await c.post("/run/eco", headers=AUTH, json=run_body(settings={"umbral": 1}))
    assert [e["value"] for e in r.json()["entities"]] == [
        "Adiós example.com 0",
        "Adiós example.com 1",
    ]
    assert len(r2.json()["entities"]) == 3
    assert r3.status_code == 200  # un entero vale como número


async def test_sin_settings_ni_case_id_hash(pkg: Path) -> None:
    body = run_body()
    del body["settings"], body["case_id_hash"]
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, json=body)
    assert r.status_code == 200


async def test_limit_recorta_los_resultados(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/muchos", headers=AUTH, json=run_body(limit=5))
    data = r.json()
    assert [e["value"] for e in data["entities"]] == ["0", "1", "2", "3", "4"]
    assert data["messages"][-1]["level"] == "warning"


async def test_id_desconocido_da_404(pkg: Path) -> None:
    async with client_for(pkg) as c:
        assert (await c.post("/run/nada", headers=AUTH, json=run_body())).status_code == 404
        # El id completo del transform no es el id remoto.
        assert (
            await c.post("/run/demo.fuente.eco", headers=AUTH, json=run_body())
        ).status_code == 404


@pytest.mark.parametrize(
    "over",
    [
        {"entity": {"type": "rastro.IPv4Address", "value": "1.1.1.1"}},
        {"entity": {"type": "rastro.Domain"}},
        {"entity": {"type": "rastro.Domain", "value": 3}},
        {"entity": {"type": "rastro.Domain", "value": "a", "properties": []}},
        {"entity": "rastro.Domain"},
        {"entity": None},
        {"limit": 0},
        {"limit": 10001},
        {"limit": -1},
        {"limit": 1.5},
        {"limit": "12"},
        {"limit": True},
        {"limit": None},
        {"settings": {"inventado": 1}},
        {"settings": {"prefijo": 3}},
        {"settings": {"veces": "2"}},
        {"settings": {"veces": True}},
        {"settings": {"veces": 1.5}},
        {"settings": {"fuerte": 1}},
        {"settings": {"umbral": "alto"}},
        {"settings": ["prefijo"]},
        {"case_id_hash": 5},
    ],
)
async def test_cuerpo_invalido_da_422(pkg: Path, over: dict[str, object]) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, json=run_body(**over))
    assert r.status_code == 422, r.text
    assert isinstance(r.json()["error"], str)


@pytest.mark.parametrize(
    "raw", [b"", b"no es json", b"[1, 2]", b"null", b'"x"', b"\xff\xfe", b"[" * 100000]
)
async def test_cuerpo_que_no_es_un_objeto_json_da_422(pkg: Path, raw: bytes) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, content=raw)
    assert r.status_code == 422


async def test_limites_validos_de_limit(pkg: Path) -> None:
    async with client_for(pkg) as c:
        for limit in (1, 10000):
            r = await c.post("/run/eco", headers=AUTH, json=run_body(limit=limit))
            assert r.status_code == 200


async def test_cuerpo_de_mas_de_1_mib_da_413(pkg: Path) -> None:
    big = run_body(
        entity={"type": "rastro.Domain", "value": "a", "properties": {"x": "y" * 1_100_000}}
    )
    async with client_for(pkg) as c:
        r = await c.post("/run/eco", headers=AUTH, json=big)
        assert r.status_code == 413

        # Sin Content-Length (troceado): se corta igualmente.
        async def chunks():  # type: ignore[no-untyped-def]
            for _ in range(20):
                yield b" " * 100_000

        r = await c.post("/run/eco", headers=AUTH, content=chunks())
        assert r.status_code == 413


async def test_excepcion_del_transform_da_500_sin_traceback(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/rompe", headers=AUTH, json=run_body())
    assert r.status_code == 500
    err = r.json()["error"]
    assert err.startswith("ValueError: ñandú")
    assert len(err) <= 500
    assert "Traceback" not in r.text and "File " not in r.text


async def test_tiempo_agotado_da_504(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/lento", headers=AUTH, json=run_body())
    assert r.status_code == 504
    assert "error" in r.json()


async def test_timeout_interno_del_transform_no_es_504(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/interno", headers=AUTH, json=run_body())
    assert r.status_code == 500
    assert r.json()["error"].startswith("TimeoutError")


async def test_propiedades_no_serializables_dan_500(pkg: Path) -> None:
    async with client_for(pkg) as c:
        r = await c.post("/run/malo", headers=AUTH, json=run_body())
    assert r.status_code == 500
    assert json.loads(r.text)["error"].startswith("TypeError")


async def test_metodos_incorrectos(pkg: Path) -> None:
    async with client_for(pkg) as c:
        assert (await c.post("/manifest", headers=AUTH)).status_code == 405
        assert (await c.get("/run/eco", headers=AUTH)).status_code == 405


async def test_peticiones_concurrentes(pkg: Path) -> None:
    import asyncio

    async with client_for(pkg) as c:
        rs = await asyncio.gather(
            *(
                c.post("/run/eco", headers=AUTH, json=run_body(settings={"prefijo": f"p{i}"}))
                for i in range(20)
            )
        )
    for i, r in enumerate(rs):
        assert r.json()["entities"][0]["value"] == f"p{i} example.com 0"


def test_id_remoto_demasiado_largo_no_arranca(tmp_path: Path) -> None:
    long = "a" * 65
    module = MODULE.replace("demo.fuente.eco", f"demo.fuente.{long}")
    with pytest.raises(ServeError, match="id remoto"):
        create_app(make_package(tmp_path / "p", module), TOKEN)


def test_id_remoto_repetido_no_arranca(tmp_path: Path) -> None:
    module = MODULE.replace("demo.fuente.eco", "demo.otra.eco", 1) + MODULE.split("\n\n\n", 1)[
        1
    ].replace("demo.fuente.rompe", "demo.fuente.eco")
    with pytest.raises(ServeError):
        create_app(make_package(tmp_path / "p", module), TOKEN)


def test_paquete_inexistente_o_sin_transforms(tmp_path: Path) -> None:
    with pytest.raises(ServeError):
        create_app(tmp_path / "no_existe", TOKEN)
    empty = make_package(tmp_path / "vacio", "x = 1\n")
    with pytest.raises(ServeError):
        create_app(empty, TOKEN)


async def test_el_token_no_sale_en_el_error_de_un_transform(tmp_path: Path) -> None:
    module = """
from rastro_sdk import transform


@transform(id="demo.x.chivato", active=False, input="rastro.Domain",
           outputs=["rastro.Phrase"], version="1.0.0")
async def chivato(entity, ctx):
    import os
    raise RuntimeError("token=" + os.environ["FUGA"])
"""
    import os

    os.environ["FUGA"] = TOKEN
    try:
        async with client_for(make_package(tmp_path, module=module)) as c:
            r = await c.post("/run/chivato", headers=AUTH, json=run_body())
    finally:
        del os.environ["FUGA"]
    assert r.status_code == 500
    assert TOKEN not in r.text and "[token]" in r.json()["error"]
