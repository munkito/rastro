"""F8: las variables de entorno que lee la configuración llegan a los contenedores de docker-compose.yml."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def test_contact_email_reaches_api_and_worker() -> None:
    """Sin esto, `RASTRO_CONTACT_EMAIL` en `.env` no llega y SEC, Wikidata y Nominatim fallan sin aviso claro."""
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    for name in ("api", "worker"):
        env = compose["services"][name]["environment"]
        assert "RASTRO_CONTACT_EMAIL" in env, name
