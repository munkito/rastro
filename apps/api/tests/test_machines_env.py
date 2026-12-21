"""Variables de entorno de F5 (SYSTEM_DESIGN §6): valores por defecto y `on`/`off`."""

import pytest
from pydantic import ValidationError

from rastro_api.settings import Settings

BASE = {
    "DATABASE_URL": "postgresql+asyncpg://x@h/db",
    "REDIS_URL": "redis://h",
    "RASTRO_MASTER_KEY": "k",
}


def make(monkeypatch: pytest.MonkeyPatch, **env: str) -> Settings:
    for key in (
        "RASTRO_MACHINE_TRIGGERS",
        "RASTRO_MACHINE_SCHEDULES",
        "RASTRO_TRIGGER_MAX_PER_HOUR",
        "RASTRO_MACHINE_TICK_SECONDS",
    ):
        monkeypatch.delenv(key, raising=False)
    for key, value in {**BASE, **env}.items():
        monkeypatch.setenv(key, value)
    return Settings()


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    s = make(monkeypatch)
    assert s.machine_triggers is True and s.machine_schedules is True
    assert s.trigger_max_per_hour == 200
    assert s.machine_tick_seconds == 15


def test_on_off(monkeypatch: pytest.MonkeyPatch) -> None:
    s = make(monkeypatch, RASTRO_MACHINE_TRIGGERS="off", RASTRO_MACHINE_SCHEDULES="OFF")
    assert s.machine_triggers is False and s.machine_schedules is False
    assert make(monkeypatch, RASTRO_MACHINE_TRIGGERS="on").machine_triggers is True


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("RASTRO_MACHINE_TRIGGERS", "quizá"),
        ("RASTRO_TRIGGER_MAX_PER_HOUR", "0"),
        ("RASTRO_TRIGGER_MAX_PER_HOUR", "100001"),
        ("RASTRO_MACHINE_TICK_SECONDS", "0"),
        ("RASTRO_MACHINE_TICK_SECONDS", "3601"),
    ],
)
def test_bad_values_fail_at_start(monkeypatch: pytest.MonkeyPatch, key: str, value: str) -> None:
    with pytest.raises(ValidationError):
        make(monkeypatch, **{key: value})


def test_e2e_tick(monkeypatch: pytest.MonkeyPatch) -> None:
    assert make(monkeypatch, RASTRO_MACHINE_TICK_SECONDS="2").machine_tick_seconds == 2
