"""F8-09: la interfaz enlaza al código fuente (AGPL-3.0, sección 13), también sin sesión."""

import pytest

from rastro_api.settings import Settings, get_settings
from tests.conftest import Client


async def test_about_without_session(anon: Client) -> None:
    r = await anon.get("/api/about")
    assert r.status_code == 200
    body = r.json()
    assert body["license"] == "AGPL-3.0-only"
    assert body["source_url"].startswith("https://")
    assert set(body) == {"name", "version", "license", "source_url"}


async def test_source_url_comes_from_setting(monkeypatch: pytest.MonkeyPatch, anon: Client) -> None:
    monkeypatch.setenv("RASTRO_SOURCE_URL", "https://git.example.org/yo/rastro-fork")
    get_settings.cache_clear()
    try:
        assert (await anon.get("/api/about")).json()["source_url"] == (
            "https://git.example.org/yo/rastro-fork"
        )
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


@pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://x.org", "http//x", "", "https://"])
def test_source_url_must_be_http(monkeypatch: pytest.MonkeyPatch, bad: str) -> None:
    monkeypatch.setenv("RASTRO_SOURCE_URL", bad)
    with pytest.raises(ValueError):
        Settings()
