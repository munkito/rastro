"""F6b-2 (ADR 0016): `key_url` y `key_check` de una fuente con clave. Cada error nombra el campo."""

from pathlib import Path
from typing import Any

import pytest
from test_verify_datasets import _package, _problems  # type: ignore[import-not-found]

ABUSE: dict[str, Any] = {
    "id": "abusech",
    "auth": "api_key",
    "docs_url": "https://abuse.ch/",
    "license": "No comercial",
    "test_call": "demo.tor.ip_exit",
    "key_url": "https://auth.abuse.ch/",
    "key_check": {
        "method": "POST",
        "url": "https://mb-api.abuse.ch/api/v1/",
        "auth": {"in": "header", "name": "Auth-Key"},
        "form": {"query": "get_info", "hash": "0" * 64},
        "ok": [200],
        "rejected": [401],
        "cost": "none",
    },
}


def _with(**over: Any) -> list[dict[str, Any]]:
    src = {**ABUSE, **over}
    return [{k: v for k, v in src.items() if v is not None}]


def _check(**over: Any) -> list[dict[str, Any]]:
    return _with(key_check={**ABUSE["key_check"], **over})


def test_key_check_valido(tmp_path: Path) -> None:
    assert _problems(_package(tmp_path, sources=_with(), datasets=[])) == []


@pytest.mark.parametrize(
    ("sources", "needle"),
    [
        (_with(key_url="http://auth.abuse.ch/"), "key_url"),
        (_check(url="http://mb-api.abuse.ch/api/v1/"), "key_check"),
        (_check(url="https://127.0.0.1/api"), "key_check.url"),
        (_check(url="https://localhost/api"), "key_check.url"),
        (_check(url="https://[::1]/api"), "key_check.url"),
        (_check(url="https://user:pw@mb-api.abuse.ch/"), "key_check.url"),
        (_check(auth={"in": "cookie", "name": "x"}), "key_check"),
        (_check(auth={"in": "header"}), "key_check.auth.name"),
        (_check(auth={"in": "query"}), "key_check.auth.name"),
        (_check(method="DELETE"), "key_check"),
        (_check(ok=[500]), "key_check"),
        (_check(form={"a": "b"}, json={"a": "b"}), "key_check: form y json"),
        (_with(auth="none"), "key_check: la fuente no tiene clave"),
        (_with(auth="none", key_check=None), "key_url: la fuente no tiene clave"),
    ],
)
def test_key_check_invalido_nombra_el_campo(
    tmp_path: Path, sources: list[dict[str, Any]], needle: str
) -> None:
    problems = _problems(_package(tmp_path, sources=sources, datasets=[]))
    assert any(needle in p for p in problems), problems


def test_basic_y_bearer_no_piden_nombre(tmp_path: Path) -> None:
    for auth in ({"in": "basic"}, {"in": "bearer"}, {"in": "basic", "username": "api"}):
        root = tmp_path / auth["in"] / str(len(auth))
        path = _package(root, sources=_check(auth=auth), datasets=[])
        assert _problems(path) == [], auth
