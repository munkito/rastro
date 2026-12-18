# ADR 0004 — El worker aplica los resultados de los transforms

- Estado: aceptada (diseño de F2 aprobado por el usuario)
- Fecha: 18/12/2026

## Contexto

SYSTEM_DESIGN §2.5 preveía que el worker publicara los resultados en Redis y que la API los convirtiera en operaciones, los persistiera y los difundiera por WebSocket. Así el resultado viaja dos veces por Redis, la API hace trabajo de escritura fuera de una petición y, si se reinicia con resultados en el canal, se pierden.

## Decisión

- El worker aplica cada lote de resultados con el mismo motor de operaciones que la edición manual (`submit_ops`), con autor `transform:<id>@<versión>` y `author_kind="transform"`, y escribe la procedencia en la misma transacción.
- Tras confirmar, publica en el canal Redis `run:{run_id}` los efectos ya fusionados (los mismos que recibe un cliente en `POST /ops`), además del log y el progreso.
- La API solo retransmite ese canal por WebSocket a los clientes suscritos, tras comprobar que el usuario puede leer el caso.

## Consecuencias

- Una sola ruta de escritura del grafo, con fusión, cuotas y registro de operaciones iguales para personas y transforms.
- El worker necesita acceso a PostgreSQL (ya lo tiene en la red `backend`) e importa el núcleo de la API.
- Un cliente que se conecte tarde no ve los mensajes ya publicados: al abrir el canal pide `GET /state` o las operaciones desde su versión, como tras un 409.
