"""Adversariales a ciegas: cron de 5 campos con minuto fijo y `next_fire` con zonas horarias."""

from __future__ import annotations

import contextlib
import itertools
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from blind_helpers import BASE, catalog, load, transforms

from rastro_sdk.machines import cron
from rastro_sdk.machines.cron import CronError, next_fire, parse
from rastro_sdk.machines.validate import validate_machine


def code(expr: str) -> str:
    with pytest.raises(CronError) as ei:
        parse(expr)
    assert ei.value.message
    return ei.value.code


def at(y: int, mo: int, d: int, h: int = 0, mi: int = 0, s: int = 0, us: int = 0) -> datetime:
    return datetime(y, mo, d, h, mi, s, us, tzinfo=UTC)


@pytest.mark.parametrize(
    "expr",
    [
        "* * * * *",
        "*/5 * * * *",
        "0,30 * * * *",
        "1-5 * * * *",
        "*/1 * * * *",
        "0-0 * * * *",
        "5,5 * * * *",
    ],
)
def test_minute_must_be_single_number(expr: str) -> None:
    assert code(expr) == "cron_minute"


@pytest.mark.parametrize(
    "expr",
    [
        "-1 * * * *",
        "+1 * * * *",
        "1.5 * * * *",
        "0x1 * * * *",
        " * * * * *",
        "a * * * *",
        "٣ * * * *",
        "1e1 * * * *",
    ],
)
def test_minute_garbage(expr: str) -> None:
    assert code(expr) in {"cron_minute", "cron_syntax", "cron_range", "cron_fields"}


@pytest.mark.parametrize(
    "expr",
    [
        "60 * * * *",
        "99 * * * *",
        "0 24 * * *",
        "0 25 * * *",
        "0 * 32 * *",
        "0 * 0 * *",
        "0 * * 13 *",
        "0 * * 0 *",
        "0 * * * 8",
        "0 * * * 9",
        "0 7-25 * * *",
        "0 */0 * * *",
        "0 5-1 * * *",
        "0 * * * 6-0",
    ],
)
def test_each_field_out_of_range(expr: str) -> None:
    assert code(expr) == "cron_range"


@pytest.mark.parametrize(
    "expr",
    [
        "",
        " ",
        "@hourly",
        "@daily",
        "@reboot",
        "0 * * *",
        "0 0 * * * *",
        "0 0 0 * * * *",
        "0 7 * * 1 2026",
        "\n",
    ],
)
def test_field_count(expr: str) -> None:
    assert code(expr) == "cron_fields"


@pytest.mark.parametrize(
    "expr",
    [
        "0 7/2 * * *",
        "0 7,,8 * * *",
        "0 , * * *",
        "0 - * * *",
        "0 7- * * *",
        "0 -7 * * *",
        "0 */ * * *",
        "0 7-9-10 * * *",
        "0 7//2 * * *",
        "0 ? * * *",
        "0 L * * *",
        "0 7 1W * *",
        "0 7 * * 1#2",
        "0 7 * * MON",
        "0 7 * JAN *",
        "0 7 * * \uff11",
    ],
)
def test_syntax_errors(expr: str) -> None:
    assert code(expr) in {"cron_syntax", "cron_range"}


@pytest.mark.parametrize(
    "expr", ["0 7 31 2 *", "0 7 30 2 *", "0 7 31 4 *", "0 7 31 6 *", "0 7 31 9 *", "0 7 31 11 *"]
)
def test_never_fires(expr: str) -> None:
    assert code(expr) == "cron_never"


def test_valid_expressions_parse() -> None:
    for e in (
        "0 7 * * 1",
        "0 * * * *",
        "30 */2 * * *",
        "0 7-9/2 * * *",
        "0 0 29 2 *",
        "0 0 31 * *",
        "59 23 31 12 *",
        "00 07 01 01 *",
        "0 7 * * 0",
        "0 7 * * 7",
        "0 0 * * 1,3,5",
        "0 1,2,3 * * *",
    ):
        parse(e)


def test_long_hostile_expression_bounded() -> None:
    assert cron.MAX_CRON_CHARS >= 20
    # Referencia de la misma ejecución: analizar una expresión corta y válida.
    t0 = time.perf_counter()
    for _ in range(20):
        parse("0 1,2,3 * * *")
    ref = (time.perf_counter() - t0) / 20
    for e in ("0 " + "1," * 100000 + "1 * * *", "0 " + "7" * 100000 + " * * *", " " * 100000):
        t0 = time.perf_counter()
        with pytest.raises(CronError) as ei:
            parse(e)
        assert time.perf_counter() - t0 < 50 * ref + 0.5
        assert len(ei.value.message) <= 400


def test_non_str_input() -> None:
    for v in (None, 5, b"0 7 * * *", ["0", "7"]):
        with pytest.raises((CronError, TypeError)):
            parse(v)  # type: ignore[arg-type]


def test_naive_after_is_value_error() -> None:
    with pytest.raises(ValueError):
        next_fire(parse("0 7 * * *"), datetime(2026, 1, 1), "UTC")


@pytest.mark.parametrize(
    "tz",
    [
        "../etc/passwd",
        "/etc/passwd",
        "Nope/Zone",
        "",
        "UTC\x00",
        "Europe/Madrid/../UTC",
        "a" * 5000,
        "Europe/мадрид",
        ".",
    ],
)
def test_invalid_timezones(tz: str) -> None:
    with pytest.raises(CronError) as ei:
        next_fire(parse("0 7 * * *"), at(2026, 1, 1), tz)
    assert ei.value.code == "cron_timezone"


def test_tz_string_or_zoneinfo_equivalent_and_result_is_utc() -> None:
    s = parse("0 7 * * *")
    a = next_fire(s, at(2026, 1, 1), "Europe/Madrid")
    b = next_fire(s, at(2026, 1, 1), ZoneInfo("Europe/Madrid"))
    assert a == b == at(2026, 1, 1, 6)
    assert a.utcoffset() == timedelta(0)


def test_strictly_after_and_microseconds() -> None:
    s = parse("0 7 * * *")
    assert next_fire(s, at(2026, 1, 1, 6), "Europe/Madrid") == at(2026, 1, 2, 6)
    assert next_fire(s, at(2026, 1, 1, 5, 59, 59, 999999), "Europe/Madrid") == at(2026, 1, 1, 6)
    assert next_fire(s, at(2026, 1, 1, 6, 0, 0, 1), "Europe/Madrid") == at(2026, 1, 2, 6)


def test_after_in_other_offset() -> None:
    s = parse("0 7 * * *")
    after = datetime(2026, 1, 1, 12, 0, tzinfo=ZoneInfo("Asia/Tokyo"))  # 03:00 UTC
    assert next_fire(s, after, "UTC") == at(2026, 1, 1, 7)


def test_madrid_spring_forward_skips_nonexistent_hour() -> None:
    s = parse("0 2 * * *")
    # 2026-03-29 02:00 no existe en Madrid: se salta ese día
    got = next_fire(s, at(2026, 3, 28, 12), "Europe/Madrid")
    assert got != at(2026, 3, 29, 0) and got != at(2026, 3, 29, 1)
    assert got == at(2026, 3, 30, 0)


def test_madrid_spring_forward_hourly_no_gaps_below_one_hour() -> None:
    s = parse("0 * * * *")
    t = at(2026, 3, 28, 22)
    seen = []
    for _ in range(8):
        t = next_fire(s, t, "Europe/Madrid")
        seen.append(t)
    assert [x.hour for x in seen] == [23, 0, 1, 2, 3, 4, 5, 6]


def test_madrid_fall_back_repeated_hour_fires_once() -> None:
    s = parse("0 2 * * *")
    fires = []
    t = at(2026, 10, 24, 12)
    for _ in range(3):
        t = next_fire(s, t, "Europe/Madrid")
        fires.append(t)
    days = [f.astimezone(ZoneInfo("Europe/Madrid")).date().isoformat() for f in fires]
    assert days == ["2026-10-25", "2026-10-26", "2026-10-27"], fires
    assert fires[1] - fires[0] >= timedelta(hours=23)


def test_madrid_fall_back_hourly_repeated_hour_once() -> None:
    s = parse("0 * * * *")
    t = at(2026, 10, 24, 21)
    out = []
    for _ in range(8):
        t = next_fire(s, t, "Europe/Madrid")
        out.append(t)
    local = [x.astimezone(ZoneInfo("Europe/Madrid")).strftime("%d %H") for x in out]
    assert len(local) == len(set(local)), local  # ninguna hora local se repite
    assert all((b - a) >= timedelta(hours=1) for a, b in itertools.pairwise(out))


def test_sao_paulo_2018_midnight_dst_skip() -> None:
    s = parse("0 0 * * *")
    got = next_fire(s, at(2018, 11, 3, 4), "America/Sao_Paulo")
    assert got == at(2018, 11, 5, 2), got  # el 4/11 a las 00:00 no existe (saltó a 01:00)


def test_sao_paulo_no_dst_now() -> None:
    s = parse("0 7 * * *")
    assert next_fire(s, at(2026, 1, 1), "America/Sao_Paulo") == at(2026, 1, 1, 10)
    assert next_fire(s, at(2026, 7, 1), "America/Sao_Paulo") == at(2026, 7, 1, 10)


def test_lord_howe_half_hour_dst_start_and_end() -> None:
    s = parse("0 * * * *")
    for start in (at(2026, 10, 3, 12), at(2026, 4, 4, 12)):  # salto de 30 min en ambos sentidos
        t = start
        out = []
        for _ in range(12):
            t = next_fire(s, t, "Australia/Lord_Howe")
            out.append(t)
        assert all(b - a >= timedelta(hours=1) for a, b in itertools.pairwise(out)), out
        loc = [x.astimezone(ZoneInfo("Australia/Lord_Howe")).strftime("%m%d %H%M") for x in out]
        assert len(set(loc)) == len(loc)


def test_lord_howe_nonexistent_half_hour() -> None:
    # 2026-10-04 02:00 -> 02:30: las 02:00 no existen
    s = parse("0 2 * * *")
    got = next_fire(s, at(2026, 10, 3, 12), "Australia/Lord_Howe")
    loc = got.astimezone(ZoneInfo("Australia/Lord_Howe"))
    assert loc.date().isoformat() == "2026-10-05" and loc.hour == 2


def test_feb_29_across_2100() -> None:
    s = parse("0 0 29 2 *")
    assert next_fire(s, at(2096, 3, 1), "UTC") == at(2104, 2, 29)
    assert next_fire(s, at(2024, 2, 29), "UTC") == at(2028, 2, 29)
    assert next_fire(s, at(2099, 1, 1), "UTC") == at(2104, 2, 29)


def test_end_of_year_and_month_rollovers() -> None:
    assert next_fire(parse("59 23 31 12 *"), at(2026, 12, 31, 23, 59), "UTC") == at(
        2027, 12, 31, 23, 59
    )
    assert next_fire(parse("0 0 31 * *"), at(2026, 1, 31), "UTC") == at(2026, 3, 31)
    assert next_fire(parse("0 0 1 1 *"), at(2026, 1, 1), "UTC") == at(2027, 1, 1)


def test_weekday_sunday_zero_and_seven_equal() -> None:
    a = next_fire(parse("0 7 * * 0"), at(2026, 1, 1), "UTC")
    b = next_fire(parse("0 7 * * 7"), at(2026, 1, 1), "UTC")
    assert a == b and a.weekday() == 6


def test_weekday_ranges_and_lists() -> None:
    s = parse("0 7 * * 1-5")
    t = at(2026, 1, 1)
    for _ in range(14):
        t = next_fire(s, t, "UTC")
        assert t.weekday() < 5


def test_extreme_after_dates_do_not_crash() -> None:
    s = parse("0 7 * * *")
    for after in (at(1970, 1, 1), at(1, 1, 1), at(2200, 6, 1)):
        try:
            r = next_fire(s, after, "Europe/Madrid")
        except (CronError, OverflowError, ValueError):
            continue
        assert r > after
    # límite del tipo datetime: no debe colgarse ni lanzar nada inesperado
    with contextlib.suppress(CronError, OverflowError, ValueError):
        next_fire(s, datetime.max.replace(tzinfo=UTC) - timedelta(days=1), "UTC")


@pytest.mark.parametrize(
    ("expr", "tz"),
    [
        ("0 7 * * *", "Europe/Madrid"),
        ("0 * * * *", "Europe/Madrid"),
        ("30 */3 * * 1-5", "America/Sao_Paulo"),
        ("0 * * * *", "Australia/Lord_Howe"),
        ("15 2 * * *", "Europe/Madrid"),
        ("0 0 29 2 *", "UTC"),
        ("0 1 * * *", "America/New_York"),
    ],
)
def test_next_fire_monotonic_and_at_least_one_hour_apart(expr: str, tz: str) -> None:
    s = parse(expr)
    t = at(2026, 1, 1)
    prev = None
    # Referencia de la misma ejecución: una sola llamada a next_fire (también calienta cachés).
    t0 = time.perf_counter()
    next_fire(s, t, tz)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    n = 1000 if expr != "0 0 29 2 *" else 60
    for _ in range(n):
        t = next_fire(s, t, tz)
        assert t.tzinfo is not None and t.utcoffset() == timedelta(0)
        if prev is not None:
            assert t > prev
            assert t - prev >= timedelta(hours=1), (prev, t)
        prev = t
    assert (
        time.perf_counter() - t0 < 3 * n * ref + 0.5
    )  # lineal en n; cuadrático sería muy superior


def test_next_fire_after_equal_to_fire_is_strict_everywhere() -> None:
    s = parse("30 5 * * *")
    for tz in ("UTC", "Europe/Madrid", "Australia/Lord_Howe", "Asia/Kolkata", "Pacific/Chatham"):
        a = next_fire(s, at(2026, 6, 1), tz)
        b = next_fire(s, a, tz)
        assert b > a


def test_odd_offset_zones() -> None:
    for tz in ("Asia/Kolkata", "Asia/Kathmandu", "Pacific/Chatham", "Pacific/Kiritimati"):
        got = next_fire(parse("0 7 * * *"), at(2026, 1, 1), tz)
        assert got.astimezone(ZoneInfo(tz)).hour == 7 and got.astimezone(ZoneInfo(tz)).minute == 0


def test_schedule_problem_in_machine_has_position() -> None:
    for sched, want in (
        ("'*/5 * * * *'", "cron_minute"),
        ("'0 7 31 2 *'", "cron_never"),
        ("'nope'", "cron_fields"),
        ("'0 99 * * *'", "cron_range"),
    ):
        text = BASE + f"schedule: {sched}\n"
        ps = validate_machine(load(text), catalog(), transforms())
        assert [p.code for p in ps] == [want], ps
        assert ps[0].line == text.count("\n") and ps[0].col >= 1 and ps[0].path == "schedule"


def test_schedule_null_or_valid_is_clean() -> None:
    for sched in ("null", "'0 7 * * 1'", "~"):
        assert validate_machine(load(BASE + f"schedule: {sched}\n"), catalog(), transforms()) == []
