# ADR 0015 — Conjuntos de datos: descargas periódicas que los transforms consultan en local

- Estado: propuesta (plan de F6b-1). Decisión de Claude; revisable.
- Fecha: 22/12/2026
- Plan: el plan interno de F6b-1 (D2)

## Contexto

Varias fuentes de F6b-1 no tienen una API de consulta por entidad, o sus condiciones piden descargar y consultar en
local: las listas de sanciones de la UE, OFAC y la ONU (§6.4 punto 23: «descargadas e indexadas en local»), la lista de
nodos de salida de Tor, el catálogo CISA KEV, los sumarios diarios del BORME («indexar en local», punto 21) y la lista
de empresas de la SEC. Son ficheros de 1 a 64 MiB que cambian cada hora o cada día.

Hacerlo dentro de cada transform obligaría a repetir descarga, topes, análisis, almacenamiento y estado en cinco
sitios, a descargar en la ruta caliente de una ejecución y a esconder los fallos al administrador. El núcleo ya ofrece
servicios comunes (cliente HTTP anti-SSRF, caché, cuotas, cola); este es uno más.

## Decisión

1. **Servicio común del núcleo** (`core/datasets/`). Un paquete de `plugins/` declara en `package.yaml` sus conjuntos
   (`datasets`): id, nombre, fuente (licencia y atribución), modo (`snapshot` o `daily`), URL y hosts permitidos,
   intervalo de actualización, topes de bytes y registros, analizador y settings.
2. **El analizador es del paquete; todo lo demás, del núcleo.** El paquete solo aporta una función pura
   `parse(files, settings, partition) -> Iterator[DatasetRecordIn]` (y, en `daily`, `urls_for_day`). El núcleo
   descarga, aísla, valida, guarda, cambia de generación, planifica y expone el estado.
3. **Solo paquetes de `plugins/`.** Un paquete instalable desde la web no puede declarar conjuntos: el analizador es
   código, y esos paquetes son solo declarativos (F6 · E5).
4. **Descarga por el cliente común:** `SafeClient` con SSRF sin rebinding, solo `https`, host inicial en la lista del
   manifiesto, redirecciones solo a `https`, tope de bytes contado al leer, plazo total y escritura en streaming a un
   temporal. User-Agent con `RASTRO_CONTACT_EMAIL` si la fuente lo pide.
5. **Análisis en un proceso hijo** con `RLIMIT_AS`, `RLIMIT_CPU` y plazo, que escribe JSON Lines; el padre valida cada
   registro (forma y tamaños) antes de cargarlo por tandas.
6. **Datos en PostgreSQL:** `datasets` (estado), `dataset_records` (registro con `data` JSONB), `dataset_names`
   (nombre y alias normalizados, índice GIN de `pg_trgm`) y `dataset_partitions` (días del modo `daily`). Generación
   nueva escrita aparte y cambio atómico; la anterior se borra después. Un fallo nunca deja el conjunto vacío.
7. **Planificación en el worker:** cron de arq cada 5 min que encola las actualizaciones vencidas de los paquetes
   activos; una actualización a la vez; «Actualizar ahora» desde la administración.
8. **Lectura solo desde transforms, sin red:** `ctx.datasets.search/get/status`, limitada a los conjuntos que el
   transform declara (`@transform(datasets=[…])`) y que son de su paquete o de sus dependencias.
9. **Administración** «Conjuntos de datos» (solo `admin`): estado, error, registros, actualizar, vaciar y settings,
   todo auditado sin valores de registros.

## Alternativas descartadas

- **Descargar dentro de cada transform** (con la caché de transforms): repetía código en cinco paquetes, descargaba
  33 MiB en la ruta de una ejecución y no dejaba ver el estado ni el error al admin.
- **Un volumen con ficheros e índices propios (SQLite por conjunto):** otro almacenamiento que respaldar, sin
  `pg_trgm` y sin transacción común con la carga; la API y el worker no comparten volumen (F6 · E5).
- **Un servicio aparte de descargas:** un contenedor más en un equipo de 15 GiB para algo que el worker ya puede hacer
  con arq.
- **OpenSanctions en vez de las listas oficiales:** licencia no comercial y la especificación pide las oficiales.

## Consecuencias

- El contrato del SDK crece (sección `datasets` del manifiesto, `ctx.datasets`, `rastro_sdk.datasets`) y el
  verificador lo comprueba. Es compatible: los paquetes que no lo usan no cambian.
- El worker gana un cron, un job y un proceso hijo por actualización; la BD, cuatro tablas y unos cientos de miles de
  filas (BORME es el mayor).
- Los transforms de estas fuentes son rápidos y no gastan cuota, pero sus datos tienen la antigüedad de la última
  actualización: cada resultado lleva `generation_at` y el transform avisa si el conjunto lleva más de tres intervalos
  sin actualizarse.
- Un índice local puede guardar datos personales fuera de cualquier caso (BORME, sanciones). Se minimiza lo que se
  guarda, se puede vaciar desde la administración y la purga por antigüedad llega con F8 (F6b-1-PLAN §6, Q1).
- Los límites por proceso del worker valen mientras haya un solo worker por despliegue.
