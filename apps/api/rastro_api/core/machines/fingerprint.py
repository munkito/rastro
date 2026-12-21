"""Huella de la definición de una machine (hallazgos de seguridad F2, F13 y F16 del 21/12/2026).

Es el SHA-256 de la definición congelada (`validation.freeze`, el mismo `definition_sha256` que
lleva una ejecución), así que vale igual para las propias (cambian con `PUT /api/machines/{ref}`)
que para las de paquete (cambian al desplegar o reinstalar). Lo que solo cambia el texto (los
comentarios del YAML) no la cambia.

- Las programaciones y los triggers guardan la huella de la versión que su dueño confirmó. Si al
  disparar ya no coincide, pierden `confirmed` (vuelve la confirmación implícita de F5-11) y se
  avisa al dueño, una vez.
- Al lanzar a mano, el cliente puede mandar la huella que revisó: si ya no es la actual, `409
  machine_changed`.
"""

from rastro_api.core.machines.registry import MachineEntry
from rastro_api.core.machines.validation import freeze


def of(entry: MachineEntry | None) -> str | None:
    """La huella actual, o `None` si la machine no existe o ya no carga."""
    if entry is None or entry.defn is None:
        return None
    return freeze(entry.defn, entry.ref)[1]
