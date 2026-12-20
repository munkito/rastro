"""El paquete de ejemplo `plugins/examples/remote` servido con `create_app`, y su aislamiento."""

from pathlib import Path

from serve_helpers import AUTH, client_for, run_body

from rastro_sdk.loader import discover_packages
from rastro_sdk.verify import verify_package

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = ROOT / "plugins" / "examples" / "remote"


async def test_manifiesto_del_ejemplo() -> None:
    async with client_for(EXAMPLE) as c:
        m = (await c.get("/manifest", headers=AUTH)).json()
    assert m["server"]["name"] == "ejemplo"
    assert {t["id"] for t in m["transforms"]} == {"dominio_a_saludo", "frase_a_palabras"}
    assert all(t["active"] is False and t["personal_data"] is False for t in m["transforms"])


async def test_saludo_usa_el_prefijo() -> None:
    async with client_for(EXAMPLE) as c:
        r = await c.post("/run/dominio_a_saludo", headers=AUTH, json=run_body())
        r2 = await c.post(
            "/run/dominio_a_saludo", headers=AUTH, json=run_body(settings={"prefijo": "Buenas"})
        )
    assert r.json()["entities"] == [
        {
            "type": "rastro.Phrase",
            "value": "Hola example.com",
            "properties": {},
            "link_label": "saludo",
        }
    ]
    assert r2.json()["entities"][0]["value"] == "Buenas example.com"


async def test_palabras_enriquece_la_misma_entidad() -> None:
    entity = {"type": "rastro.Phrase", "value": "Hola example.com", "properties": {}}
    async with client_for(EXAMPLE) as c:
        r = await c.post("/run/frase_a_palabras", headers=AUTH, json=run_body(entity=entity))
        bad = await c.post("/run/frase_a_palabras", headers=AUTH, json=run_body())
    [out] = r.json()["entities"]
    assert (out["type"], out["value"], out["properties"]) == (
        "rastro.Phrase",
        "Hola example.com",
        {"palabras": 2},
    )
    assert bad.status_code == 422  # un dominio no es una frase


def test_el_ejemplo_cumple_el_contrato() -> None:
    report = verify_package(EXAMPLE, [ROOT / "plugins" / "core"])
    assert report.ok, report.problems
    assert report.transforms == 2


def test_el_servidor_no_carga_los_ejemplos_como_plugin() -> None:
    names = {p.name for p in discover_packages(ROOT / "plugins")}
    assert "examples" not in names and "remote" not in names and "ejemplo" not in names
    assert not (ROOT / "plugins" / "examples" / "package.yaml").exists()
