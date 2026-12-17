# ADR 0002 — La fusión solo existe en el servidor

- Estado: aceptada (decisión del usuario)
- Fecha: 17/12/2026

## Contexto

El primer diseño implementaba las reglas de fusión dos veces, en Python (servidor) y en TypeScript (cliente), con vectores de prueba compartidos, para pintar las altas de forma optimista ya fusionadas. Eso son dos implementaciones de la parte más delicada del modelo, con riesgo de que diverjan.

## Decisión

- Las reglas de fusión existen **solo en el servidor** (`apps/api/rastro_api/core/graph/merge.py`).
- El cliente pinta las entidades que crea (alta manual, pegado, edición del valor) al momento como **provisionales**, con un estilo atenuado y sin fusionar.
- El servidor responde con la operación fusionada y un mapa `id provisional → id definitivo`. El cliente sustituye las provisionales, quita las absorbidas y traslada la selección.
- Las ediciones que no pueden provocar fusión (mover, nota, bookmark, peso, estilo, borrar) siguen siendo optimistas.

## Consecuencias

- Una sola implementación que probar (TDD en Python). Desaparece `merge-cases.json`.
- Durante unos milisegundos pueden verse duplicados atenuados que luego se unen. Es aceptable con el servidor en local; si se nota, se puede agrupar la sustitución en un solo fotograma.
- El cliente tiene que gestionar el mapa de ids para la selección, el panel de detalle y la pila de deshacer.
