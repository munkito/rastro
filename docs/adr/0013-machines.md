# ADR 0013 — Machines: contenido declarativo de plugin, ejecutadas en el servidor como máquina de estados

- Estado: propuesta (plan de F5). Decidido por Claude; revisable.
- Fecha: 21/12/2026
- Plan: el plan interno de F5

## Contexto

La especificación (PROMPT §7) pide machines en YAML, editables en la interfaz con validación en vivo, con pasos
(`run`, `parallel`, `filter`, `select`, `delete_unselected`, `bookmark`, `prompt_user` y `wait`), triggers sobre
entidades nuevas, ejecución programada con diff y aviso, pausa y cancelación, y cinco machines de ejemplo. Las
expresiones se evalúan con un evaluador restringido, nunca con `eval`. El motor de transforms ya resuelve en el
servidor caché, cuotas, reparto justo, base jurídica, procedencia y auditoría. Los paquetes instalables desde la web
son solo declarativos.

Hay dos riesgos de fondo: que una automatización desatendida gaste cuota o trate datos personales sin que nadie lo
decida, y que un YAML o una expresión de terceros sirva para ejecutar código o colgar el servidor.

## Decisión

1. **Las machines son contenido declarativo de plugin.**
   - Viven en `plugins/<paquete>/machines/*.yaml`, en paquetes instalables (también declarativos) o en la BD
     (machines propias del editor, `custom.<uuid>`).
   - El contrato es un JSON Schema (`packages/schema/machine.schema.json`) más un validador semántico del SDK, que usan
     igual `rastro-sdk verify`, la instalación de paquetes y el editor.
   - Solo pueden usar transforms instalados y habilitados.
2. **Se ejecutan en el servidor, como una máquina de estados persistida** (`machine_runs`), que el worker avanza paso a
   paso con arq y un barrido periódico.
   - Cada `run` crea ejecuciones de transform normales: no hay un segundo camino hacia las fuentes.
   - La definición se congela al lanzar.
   - Pausa, reanudar y cancelar son cooperativos.
   - Hay topes de pasos, entidades, jobs y duración.
   - Una ejecución activa por grafo y usuario.
   - Corre como su autor, con permisos y base jurídica comprobados antes de cada paso.
3. **Evaluador propio.** Tokenizador y analizador escritos a mano, con una gramática cerrada, semántica total y topes
   de longitud, tokens, profundidad y coste. `matches` usa RE2. Nunca `eval`, `exec`, `ast` ni plantillas.
4. **Conjunto de trabajo y alcance.**
   - Cada paso actúa sobre el conjunto de trabajo, y `select` puede volver a todo lo que la ejecución tocó.
   - `delete_unselected` solo borra lo que crearon sus propias ejecuciones, nunca datos del usuario, en una operación
     que se deshace de una vez.
5. **Confirmación.** `prompt_user` para la ejecución hasta que alguien con escritura responde, con plazo. Los pasos
   que gastan cuota de una clave o tratan datos personales piden confirmación implícita, salvo que el autor la diera
   al lanzar (o al crear la programación o activar el trigger).
6. **Triggers por grafo y por cursor.**
   - Se activan grafo a grafo.
   - El worker lee el registro de operaciones desde un cursor, fuera de la petición.
   - Contra los bucles: profundidad 3 por procedencia, sin auto-disparo, tope por hora e interruptor global.
7. **Programación con cron reducido.**
   - Minuto fijo, así que el intervalo mínimo es de 1 h; con zona horaria.
   - El diff marca entidades nuevas y desaparecidas con propiedades (`watch_status`). Nunca borra.
   - Avisa en la aplicación y por un webhook del `admin`: `SafeClient`, HMAC-SHA256 y sin datos personales.
   - El correo queda pendiente, como plugin posterior.
8. **La herramienta MCP `run_machine` es de F7.** F5 deja la API REST que usará.

## Alternativas descartadas

- **Ejecutar la machine en el navegador** (como Maltego en el cliente). No sobrevive a cerrar la pestaña, no permite
  programar ni triggers, y duplicaría permisos y topes en el cliente.
- **Un DSL en Python o expresiones con `eval`, `ast` o Jinja «en un sandbox».** Los sandboxes de Python se escapan; la
  especificación lo prohíbe.
- **Evaluar los triggers dentro de `submit_ops`.** Añade trabajo y fallos a la ruta caliente de todas las escrituras y
  no cubre bien los reinicios; el cursor sobre el registro es idempotente y cubre a todos los que escriben.
- **Marcar el diff con overlays.** Pisarían los overlays del usuario; las propiedades se pueden filtrar y colorear con
  «Ver por».
- **Webhook con URL por usuario.** Abre SSRF y la fuga de datos a cualquier analista; queda en manos del `admin`.

## Consecuencias

- Migración 0012 con las tablas de machines, ejecuciones, triggers, programaciones, avisos y webhooks, y columnas
  nuevas en `transform_runs`.
- El worker tiene un cron de arq (cada 15 s) y la recuperación al arrancar cierra los jobs de transform huérfanos.
- Un paquete instalable puede traer machines; el verificador y la instalación las validan.
- La web carga CodeMirror 6 bajo demanda, con un presupuesto de peso comprobado en `check_full.sh`.
- El aviso por correo y un editor visual de pasos quedan fuera de F5.
