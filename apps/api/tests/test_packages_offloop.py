"""Instalar un paquete no congela la API (F6c, hallazgos F1 y F4 del escaneo del 23/12/2026):
los patrones y las machines se revisan fuera del bucle de eventos, y lo que pasa de los topes del
esquema se rechaza antes de compilar nada (CWE-770)."""

import threading
from typing import Any

import pytest

from rastro_api.core.packages import install as inst
from rastro_api.core.packages.errors import Rejected
from rastro_sdk import catalog_regex
from rastro_sdk.package_archive import PackageArchive
from tests.conftest import Client
from tests.package_fixtures import upload, widget
from tests.test_machines_install import machine, zip_with


def archive_of(types: list[dict[str, Any]], machines: dict[str, Any] | None = None) -> Any:
    return PackageArchive({"id": "acme"}, {}, types, machines or {})


def no_compile(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(pattern: str) -> Any:
        raise AssertionError(f"no debía compilarse: {pattern[:20]}")

    monkeypatch.setattr(catalog_regex, "compile_catalog_regex", boom)


def test_validation_mas_larga_que_el_esquema_se_rechaza_sin_compilar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    t = widget()
    t["properties"][0]["validation"] = "[a-z]" * 103  # 515 > 512
    no_compile(monkeypatch)
    with pytest.raises(Rejected) as exc:
        inst.check_regexes(archive_of([t]))
    assert exc.value.code == "package_invalid"
    assert "acme.Widget.serial.validation" in str(exc.value.extra)


def test_regex_detect_mas_larga_que_el_esquema_se_rechaza_sin_compilar(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ok = widget(name="Ok")
    ok["properties"][0]["validation"] = "^a$"
    long = widget(regex_detect="^" + "a" * 1024 + "$")
    no_compile(monkeypatch)
    with pytest.raises(Rejected) as exc:
        inst.check_regexes(archive_of([ok, long]))
    assert exc.value.code == "package_invalid"
    assert "acme.Widget.regex_detect" in str(exc.value.extra)


def test_demasiados_patrones_se_rechazan_sin_compilar(monkeypatch: pytest.MonkeyPatch) -> None:
    types = [widget(name=f"W{i}", regex_detect="^a$") for i in range(inst.MAX_PATTERNS + 1)]
    no_compile(monkeypatch)
    with pytest.raises(Rejected) as exc:
        inst.check_regexes(archive_of(types))
    assert exc.value.code == "package_invalid"


def test_patrones_dentro_de_los_topes_se_siguen_revisando() -> None:
    t = widget()
    t["properties"][0]["validation"] = r"^(x)\1$"
    with pytest.raises(Rejected) as exc:
        inst.check_regexes(archive_of([t]))
    assert exc.value.code == "type_regex_unsupported"


def test_demasiadas_machines_se_rechazan() -> None:
    machines = {f"machines/m{i}.yaml": object() for i in range(inst.MAX_MACHINES + 1)}
    with pytest.raises(Rejected) as exc:
        inst.check_limits(archive_of([widget()], machines))
    assert exc.value.code == "package_invalid"


async def test_patrones_y_machines_se_revisan_fuera_del_bucle(
    admin: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop_thread = threading.get_ident()
    seen: dict[str, int] = {}
    real_regexes, real_check = inst.check_regexes, inst.check

    def spy_regexes(archive: Any) -> None:
        seen["regexes"] = threading.get_ident()
        real_regexes(archive)

    def spy_check(*args: Any) -> Any:
        seen["machines"] = threading.get_ident()
        return real_check(*args)

    monkeypatch.setattr(inst, "check_regexes", spy_regexes)
    monkeypatch.setattr(inst, "check", spy_check)
    r = await upload(admin, zip_with({"machines/huella.yaml": machine()}))
    assert r.status_code == 201, r.text
    assert set(seen) == {"regexes", "machines"}
    assert seen["regexes"] != loop_thread and seen["machines"] != loop_thread
