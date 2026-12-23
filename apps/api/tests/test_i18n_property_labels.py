"""Toda propiedad de un tipo de entidad tiene etiqueta en español e inglés (F6b-2: «Birth date»)."""

import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def _property_names() -> set[str]:
    names: set[str] = set()
    for f in ROOT.glob("plugins/*/entities/*.yaml"):
        for entity in yaml.safe_load(f.read_text()) or []:
            names |= {p["name"] for p in entity.get("properties", [])}
    return names


def test_cada_propiedad_tiene_etiqueta_en_los_dos_idiomas() -> None:
    names = _property_names()
    assert len(names) > 50  # se leyeron los tipos de verdad
    for lang in ("es", "en"):
        catalog = json.loads((ROOT / f"apps/web/src/i18n/{lang}.json").read_text())
        labels = catalog["graph"]["property"]
        assert sorted(names - set(labels)) == [], lang
