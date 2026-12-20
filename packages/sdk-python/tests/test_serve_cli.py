"""`rastro-sdk serve`: arranque desde la línea de órdenes."""

from pathlib import Path

import pytest
from serve_helpers import TOKEN, make_package

from rastro_sdk.cli import main


def test_sin_token_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("RASTRO_REMOTE_TOKEN", raising=False)
    assert main(["serve", str(make_package(tmp_path / "p"))]) == 2
    assert "RASTRO_REMOTE_TOKEN" in capsys.readouterr().err


def test_token_corto_no_arranca(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RASTRO_REMOTE_TOKEN", "x" * 31)
    assert main(["serve", str(make_package(tmp_path / "p"))]) == 2


def test_paquete_invalido_no_arranca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("RASTRO_REMOTE_TOKEN", TOKEN)
    assert main(["serve", str(tmp_path / "nada")]) == 1
    assert "ERROR" in capsys.readouterr().err


def test_arranca_con_host_y_puerto(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))
    monkeypatch.setenv("RASTRO_REMOTE_TOKEN", TOKEN)
    assert main(["serve", str(make_package(tmp_path / "p"))]) == 0
    assert (
        main(["serve", str(make_package(tmp_path / "q")), "--host", "10.0.0.1", "--port", "9"]) == 0
    )
    assert calls[0]["host"] == "127.0.0.1" and calls[0]["port"] == 8090
    assert calls[1]["host"] == "10.0.0.1" and calls[1]["port"] == 9
