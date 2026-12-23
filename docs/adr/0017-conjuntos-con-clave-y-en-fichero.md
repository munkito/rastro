# ADR 0017 — Conjuntos de datos con clave y en fichero (GeoLite2)

- **Estado:** aceptada (23/12/2026, F6b-3). Decisión de Claude; revisable.
- **Contexto:** MaxMind GeoLite2 se descarga con `account_id:license_key` (Basic), redirige a su almacén, pesa más
  que el techo de 64 MiB de los conjuntos (City) y son millones de redes: como registros en PostgreSQL (ADR 0015)
  sería lento de cargar y de consultar. Su EULA obliga a destruir las versiones antiguas a los 30 días de una nueva,
  a atribuir y prohíbe identificar o ubicar a una persona u hogar.
- **Decisión:**
  1. `auth: source_key` en un conjunto: la descarga lleva la clave de la organización de su fuente (`auth: api_key`)
     en `Authorization: Basic`. Sin clave o con otra forma, el conjunto falla con qué hacer y sin descargar. La clave
     nunca sale en errores, auditoría ni registros; httpx no la reenvía si la descarga redirige a otro host.
  2. `mode: file` con `format: mmdb`: una sola URL; el extractor del paquete (`extract(files, settings, out)`)
     corre en el proceso hijo con sus límites y deja un fichero; el núcleo lo abre con `maxminddb` y solo si es
     válido lo instala en `RASTRO_DATASET_FILES_DIR/<id>/gen-<n>.mmdb` (volumen `dataset_files` del worker), cambia
     de generación y borra la anterior. Techo propio de 128 MiB.
  3. Antes de descargar, un `HEAD` compara `Last-Modified` (no gasta las 30 descargas diarias de GeoLite2).
  4. Lectura con `ctx.datasets.lookup(id, ip)` (SDK, con lector falso `load_networks`); si el fichero vigente falta,
     el conjunto queda «sin datos» y se vuelve a descargar.
  5. Un conjunto en fichero sin comprobación correcta en 30 días se borra y queda «sin datos» (`dataset.expired`).
- **Alternativas descartadas:** CSV de GeoLite2 como registros (millones de filas, minutos de carga cada día);
  guardar el MMDB en PostgreSQL (`bytea` de 60 MB que cada worker tendría que bajar); una URL con la clave en la
  query (acaba en registros); seguir la redirección con la cabecera (la vería el almacén).
- **Consecuencias:** un volumen más en el worker; el esquema del manifiesto gana `mode: file`, `format` y `auth`
  (opcionales y compatibles); dependencia `maxminddb` (Apache-2.0) y, en pruebas, `mmdb-writer` (MIT). Con varios
  workers, cada uno necesitaría su volumen o uno compartido (hoy hay uno).
