"""Cron de 5 campos con el minuto fijo (F5-18) y `next_fire` con zona horaria."""

from datetime import UTC, datetime, timedelta
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from rastro_sdk.machines.cron import CronError, CronSpec, next_fire, parse

MAD = ZoneInfo("Europe/Madrid")


def _code(expr: str) -> str:
    with pytest.raises(CronError) as exc:
        parse(expr)
    return exc.value.code


def test_parse_basico() -> None:
    spec = parse("0 7 * * 1")
    assert isinstance(spec, CronSpec)
    assert spec.minute == 0 and spec.hours == frozenset({7}) and spec.weekdays == frozenset({1})
    assert spec.text == "0 7 * * 1"


def test_listas_rangos_y_pasos() -> None:
    spec = parse("15 */6 1,15 1-3 1-5/2")
    assert spec.hours == frozenset({0, 6, 12, 18})
    assert spec.days == frozenset({1, 15})
    assert spec.months == frozenset({1, 2, 3})
    assert spec.weekdays == frozenset({1, 3, 5})


def test_domingo_vale_0_y_7() -> None:
    assert parse("0 0 * * 7").weekdays == frozenset({0})
    assert parse("0 0 * * 5-7").weekdays == frozenset({5, 6, 0})


@pytest.mark.parametrize("expr", ["* 7 * * *", "0,30 7 * * *", "*/15 * * * *", "0-5 * * * *"])
def test_minuto_que_no_es_un_numero_se_rechaza(expr: str) -> None:
    assert _code(expr) == "cron_minute"


@pytest.mark.parametrize("expr", ["0 7 * *", "0 7 * * * *", "", "   "])
def test_numero_de_campos(expr: str) -> None:
    assert _code(expr) == "cron_fields"


@pytest.mark.parametrize(
    "expr",
    ["60 * * * *", "0 24 * * *", "0 0 0 * *", "0 0 32 * *", "0 0 * 0 *", "0 0 * 13 *",
     "0 0 * * 8", "0 5-2 * * *", "0 */0 * * *", "0 */24 * * *"],
)  # fmt: skip
def test_fuera_de_rango(expr: str) -> None:
    assert _code(expr) == "cron_range"


@pytest.mark.parametrize(
    "expr",
    ["0 a * * *", "0 1,,2 * * *", "0 1- * * *", "0 MON * * *", "0 1/2 * * *", "0 -1 * * *",
     "0 +1 * * *", "0 \u0661 * * *"],  # el último, un dígito arábigo
)  # fmt: skip
def test_sintaxis(expr: str) -> None:
    assert _code(expr) == "cron_syntax"


def test_texto_demasiado_largo() -> None:
    assert _code("0 " + ",".join(["1"] * 200) + " * * *") == "cron_syntax"


def test_fecha_imposible() -> None:
    assert _code("0 0 30 2 *") == "cron_never"
    assert _code("0 0 31 4,6,9,11 *") == "cron_never"
    parse("0 0 31 4,5 *")  # mayo sí tiene 31


def _at(y: int, mo: int, d: int, h: int = 0, mi: int = 0, tz: ZoneInfo = MAD) -> datetime:
    return datetime(y, mo, d, h, mi, tzinfo=tz)


def test_next_fire_es_estrictamente_posterior_y_en_utc() -> None:
    spec = parse("0 7 * * *")
    first = next_fire(spec, _at(2026, 6, 1, 6, 59), MAD)
    assert first == _at(2026, 6, 1, 7)
    assert first.tzinfo == UTC
    assert next_fire(spec, first, MAD) == _at(2026, 6, 2, 7)


def test_next_fire_acepta_el_nombre_de_la_zona() -> None:
    assert next_fire(parse("0 7 * * *"), _at(2026, 6, 1), "Europe/Madrid") == _at(2026, 6, 1, 7)


def test_next_fire_rechaza_fechas_sin_zona_y_zonas_desconocidas() -> None:
    with pytest.raises(ValueError):
        next_fire(parse("0 7 * * *"), datetime(2026, 1, 1), MAD)
    with pytest.raises(CronError) as exc:
        next_fire(parse("0 7 * * *"), _at(2026, 1, 1), "Marte/Olympus")
    assert exc.value.code == "cron_timezone"


def test_cambio_de_hora_de_primavera_salta_la_hora_que_no_existe() -> None:
    # 29/03/2026: en Madrid se pasa de 02:00 a 03:00; las 02:30 no existen.
    spec = parse("30 2 * * *")
    got = next_fire(spec, _at(2026, 3, 28, 12), MAD)
    assert got == _at(2026, 3, 30, 2, 30)
    # Una hora que sí existe ese día no se toca.
    assert next_fire(parse("30 3 * * *"), _at(2026, 3, 28, 12), MAD) == _at(2026, 3, 29, 3, 30)


def test_cambio_de_hora_de_otono_ejecuta_una_vez_la_hora_repetida() -> None:
    # 25/10/2026: en Madrid las 03:00 vuelven a ser las 02:00; las 02:30 pasan dos veces.
    spec = parse("30 2 * * *")
    first = next_fire(spec, _at(2026, 10, 24, 12), MAD)
    assert first == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)  # la primera, en horario de verano
    again = next_fire(spec, first, MAD)
    assert again == _at(2026, 10, 26, 2, 30)  # no repite a las 01:30 UTC
    # Ni aunque se pregunte desde la segunda pasada.
    assert next_fire(spec, datetime(2026, 10, 25, 1, 0, tzinfo=UTC), MAD) == again


def test_cada_hora_en_el_cambio_de_otono_no_duplica() -> None:
    spec = parse("0 * * * *")
    t = datetime(2026, 10, 24, 22, 0, tzinfo=UTC)
    seen = []
    for _ in range(6):
        t = next_fire(spec, t, MAD)
        seen.append(t)
    local = [t.astimezone(MAD).replace(tzinfo=None) for t in seen]
    assert len(set(local)) == len(local)  # las 02:00 locales, una sola vez
    gaps = [b - a for a, b in pairwise(seen)]
    assert gaps.count(timedelta(hours=2)) == 1 and gaps.count(timedelta(hours=1)) == 4


def test_29_de_febrero() -> None:
    spec = parse("0 12 29 2 *")
    assert next_fire(spec, _at(2026, 1, 1), MAD) == _at(2028, 2, 29, 12)
    assert next_fire(spec, _at(2028, 2, 29, 12), MAD) == _at(2032, 2, 29, 12)
    # 2100 no es bisiesto: de 2096 se salta a 2104.
    assert next_fire(spec, _at(2096, 3, 1), MAD) == _at(2104, 2, 29, 12)


def test_dia_del_mes_o_de_la_semana_como_cron_clasico() -> None:
    spec = parse("0 9 13 * 5")  # el 13 de cada mes o cualquier viernes
    got = next_fire(spec, _at(2026, 2, 1), MAD)
    assert got == _at(2026, 2, 6, 9)  # viernes 6
    assert next_fire(spec, _at(2026, 2, 12, 10), MAD) == _at(2026, 2, 13, 9)  # viernes 13


def test_solo_dia_de_la_semana() -> None:
    assert next_fire(parse("0 7 * * 1"), _at(2026, 12, 21, 8), MAD) == _at(2026, 12, 28, 7)


def test_desde_otra_zona() -> None:
    after = datetime(2026, 6, 1, 0, 0, tzinfo=ZoneInfo("America/New_York"))
    # Las 00:00 de Nueva York son las 06:00 de Madrid: aún da tiempo a las 07:00 del mismo día.
    assert next_fire(parse("0 7 * * *"), after, MAD) == _at(2026, 6, 1, 7)
