"""Subconjunto de cron de 5 campos para las programaciones de machines (F5-PLAN §1.7, F5-18).

`minuto hora día-del-mes mes día-de-la-semana`:
- el minuto es **un solo número** (0-59): el intervalo mínimo es de 1 h;
- los demás admiten `*`, número, lista (`1,15`), rango (`1-5`) y paso (`*/6`, `1-5/2`);
- día de la semana 0-7 (0 y 7 son domingo); sin nombres (`MON`, `JAN`);
- como en cron clásico, si se restringen el día del mes y el de la semana, vale cualquiera.

`next_fire` calcula la siguiente ejecución en la zona IANA de la programación. Con el cambio de
hora, una hora que no existe se salta y una repetida se ejecuta una sola vez (la primera pasada).
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_CRON_CHARS = 100
# Un 29 de febrero puede tardar 8 años (2096 → 2104); con 9 hay margen.
_SEARCH_DAYS = 366 * 9
_NUM = re.compile(r"^[0-9]{1,2}$")
_DAYS_IN_MONTH = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)  # febrero con el 29
_FIELDS = (("hora", 0, 23), ("día del mes", 1, 31), ("mes", 1, 12), ("día de la semana", 0, 7))


class CronError(ValueError):
    """Expresión cron no válida. `code`: `cron_fields`, `cron_minute`, `cron_range`,
    `cron_syntax`, `cron_never` o `cron_timezone`."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class CronSpec:
    text: str
    minute: int
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = domingo
    days_any: bool  # el día del mes era `*`
    weekdays_any: bool  # el día de la semana era `*`


def _number(raw: str, name: str, lo: int, hi: int) -> int:
    if not _NUM.fullmatch(raw):
        raise CronError("cron_syntax", f"{name}: «{raw[:20]}» no es un número")
    value = int(raw)
    if not lo <= value <= hi:
        raise CronError("cron_range", f"{name}: {value} está fuera de {lo}-{hi}")
    return value


def _part(part: str, name: str, lo: int, hi: int) -> set[int]:
    base, slash, step_raw = part.partition("/")
    if base == "*":
        start, end = lo, hi
    elif "-" in base:
        a, _, b = base.partition("-")
        start, end = _number(a, name, lo, hi), _number(b, name, lo, hi)
        if start > end:
            raise CronError("cron_range", f"{name}: el rango {base} va al revés")
    elif slash:
        raise CronError("cron_syntax", f"{name}: el paso solo va con «*» o con un rango")
    else:
        start = end = _number(base, name, lo, hi)
    step = 1
    if slash:
        step = _number(step_raw, name, 0, 99)
        if not 1 <= step <= max(end - start, 1):
            raise CronError("cron_range", f"{name}: el paso {step} no cabe en {start}-{end}")
    return set(range(start, end + 1, step))


def _field(raw: str, name: str, lo: int, hi: int) -> frozenset[int]:
    out: set[int] = set()
    for part in raw.split(","):
        if not part:
            raise CronError("cron_syntax", f"{name}: lista con un elemento vacío")
        out |= _part(part, name, lo, hi)
    return frozenset(out)


def parse(expr: str) -> CronSpec:
    """Analiza la expresión. Lanza `CronError` con un mensaje en español."""
    if not isinstance(expr, str) or len(expr) > MAX_CRON_CHARS:
        raise CronError("cron_syntax", f"la expresión cron pasa de {MAX_CRON_CHARS} caracteres")
    fields = expr.split()
    if len(fields) != 5:
        raise CronError(
            "cron_fields", "hacen falta 5 campos: minuto hora día-del-mes mes día-de-la-semana"
        )
    if any(c in fields[0] for c in "*,-/"):
        raise CronError(
            "cron_minute",
            "el minuto debe ser un solo número (0-59): el intervalo mínimo es de una hora",
        )
    minute = _number(fields[0], "minuto", 0, 59)
    hours, days, months, wdays = (
        _field(raw, name, lo, hi) for raw, (name, lo, hi) in zip(fields[1:], _FIELDS, strict=True)
    )
    spec = CronSpec(
        text=expr,
        minute=minute,
        hours=hours,
        days=days,
        months=months,
        weekdays=frozenset(d % 7 for d in wdays),
        days_any=fields[2] == "*",
        weekdays_any=fields[4] == "*",
    )
    if spec.weekdays_any and not any(
        d <= _DAYS_IN_MONTH[m - 1] for m in spec.months for d in spec.days
    ):
        raise CronError("cron_never", "esa combinación de día y mes no existe nunca")
    return spec


def _day_matches(spec: CronSpec, day: date) -> bool:
    if day.month not in spec.months:
        return False
    dom = day.day in spec.days
    dow = (day.weekday() + 1) % 7 in spec.weekdays
    if spec.days_any or spec.weekdays_any:
        return dom and dow
    return dom or dow


def _zone(tz: str | ZoneInfo) -> ZoneInfo:
    if isinstance(tz, ZoneInfo):
        return tz
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise CronError("cron_timezone", f"zona horaria desconocida: {str(tz)[:64]}") from None


def _exists(local: datetime, zone: ZoneInfo) -> bool:
    """La hora local existe (no cae en el salto de primavera)."""
    back = local.astimezone(UTC).astimezone(zone)
    return back.replace(tzinfo=None) == local.replace(tzinfo=None)


def next_fire(spec: CronSpec, after: datetime, tz: str | ZoneInfo) -> datetime:
    """La primera ejecución estrictamente posterior a `after` (con zona), en UTC."""
    if after.tzinfo is None or after.utcoffset() is None:
        raise ValueError("after debe llevar zona horaria")
    zone = _zone(tz)
    start = after.astimezone(zone).date() - timedelta(days=1)
    for n in range(_SEARCH_DAYS):
        day = start + timedelta(days=n)
        if not _day_matches(spec, day):
            continue
        for hour in sorted(spec.hours):
            # fold=0: de una hora repetida (otoño) solo cuenta la primera pasada.
            local = datetime(day.year, day.month, day.day, hour, spec.minute, tzinfo=zone, fold=0)
            if not _exists(local, zone):
                continue
            fire = local.astimezone(UTC)
            if fire > after:
                return fire
    raise CronError("cron_never", "la programación no se ejecuta en los próximos años")
