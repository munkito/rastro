# ADR 0005 — Los normalizadores de valores siguen en el núcleo

- Estado: propuesta (el usuario puede objetar)
- Fecha: 18/12/2026

## Contexto

La regla 7 pide que todo lo funcional vaya en plugins. Los normalizadores (`idna` para dominios, `phonenumbers` para teléfonos, minúsculas y formas canónicas de IP y hashes) calculan `value_norm`, que decide cuándo dos entidades son la misma.

## Decisión

Los normalizadores son un **servicio común del núcleo** (`core/graph/normalize.py`), como el cifrado o el registro de operaciones. Un tipo de entidad elige su normalizador por nombre en su YAML, de una lista cerrada; un paquete no puede añadir ni sustituir normalizadores.

## Consecuencias

- La identidad de las entidades no depende de qué paquetes estén activos: desactivar un paquete no cambia qué se fusiona.
- La fusión sigue teniendo una sola implementación probada (ADR 0002).
- Un tipo nuevo que necesite otra normalización requiere un cambio en el núcleo con su prueba; se acepta porque es raro y delicado.
