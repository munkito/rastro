"""Asistente de credenciales en la terminal (F6b-2, D4): elige una fuente con clave, enseña dónde
se consigue y sus condiciones, pide la clave sin mostrarla, la comprueba con el `key_check` del
manifiesto y solo la guarda si vale (o si se confirma cuando no se ha podido comprobar).

    python -m rastro_api.credentials_cli asistente [fuente]

La entrada, la comprobación y el guardado se inyectan (`WizardIO`) para probarlo sin BD ni red.
La clave nunca se escribe en la salida.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from rastro_api.core.secrets import key_check

Sources = Sequence[tuple[str, dict[str, Any]]]
VERDICT = {
    "valid": "la clave vale",
    "rejected": "la fuente rechaza la clave",
    "quota": "la fuente no tiene cuota ahora para comprobarla",
    "unreachable": "no se ha podido contactar con la fuente",
    "unknown": "la respuesta de la fuente no dice si vale",
}


@dataclass(frozen=True)
class WizardIO:
    ask: Callable[[str], str]
    secret: Callable[[str], str]
    check: Callable[[dict[str, Any], str], Awaitable[str]]
    store: Callable[[str, str, str | None], Awaitable[None]]
    say: Callable[[str], None]


def key_url(sources: Sources, source_id: str) -> str | None:
    """Dónde se consigue la clave: `key_url`, o la documentación si no la hay."""
    raw = next((r for _, r in sources if r["id"] == source_id), None)
    if raw is None:
        return None
    return raw.get("key_url") or raw.get("signup_url") or raw.get("docs_url")


def _pick(sources: Sources, io: WizardIO, configured: set[str]) -> dict[str, Any] | None:
    io.say("Fuentes con clave:")
    for n, (pkg, raw) in enumerate(sources, 1):
        state = "configurada" if raw["id"] in configured else "sin clave"
        io.say(f"  {n:>2}. {raw['id']:<20} {pkg:<14} {state}")
    answer = io.ask("Número de la fuente (Intro para salir): ").strip()
    if not answer.isdigit() or not 1 <= int(answer) <= len(sources):
        return None
    return sources[int(answer) - 1][1]


def _yes(io: WizardIO, prompt: str) -> bool:
    return io.ask(f"{prompt} [s/N]: ").strip().lower() in {"s", "si", "sí", "y", "yes"}


async def run(
    sources: Sources, source_id: str | None, io: WizardIO, *, configured: set[str]
) -> int:
    """0 si se guarda una clave; 1 si no."""
    raw = (
        _pick(sources, io, configured)
        if source_id is None
        else next((r for _, r in sources if r["id"] == source_id), None)
    )
    if raw is None:
        io.say(
            "No se ha elegido ninguna fuente con clave."
            if source_id is None
            else f"No hay ninguna fuente con clave llamada {source_id}."
        )
        return 1
    sid = str(raw["id"])
    io.say(f"\n{sid}")
    io.say(
        f"  Dónde conseguir la clave: {key_url(sources, sid) or 'sin dirección en el manifiesto'}"
    )
    for label, field in (("Licencia", "license"), ("Cuota", "quota")):
        if raw.get(field):
            io.say(f"  {label}: {raw[field]}")
    secret = io.secret(f"Clave de {sid} (no se muestra): ").strip()
    if not secret:
        io.say("Clave vacía: no se guarda nada.")
        return 1
    check = raw.get("key_check")
    result: str | None = None
    if isinstance(check, dict):
        try:
            result = await io.check(check, secret)
        except key_check.KeyCheckError as exc:
            io.say(f"No se ha comprobado: {exc}.")
            return 1
        io.say(f"Comprobación: {VERDICT.get(result, result)}.")
        if result == "rejected":
            return 1
        if result != "valid" and not _yes(io, "¿Guardarla igualmente?"):
            return 1
    elif not _yes(io, "Esta fuente no tiene comprobación. ¿Guardar la clave?"):
        return 1
    await io.store(sid, secret, result)
    io.say(f"Clave de {sid} guardada (cifrada).")
    return 0
