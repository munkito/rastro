# ADR 0010 — Los formatos de importación y exportación son plugins

- Estado: aceptada (diseño de F4 aprobado por el usuario el 19/12/2026)
- Fecha: 19/12/2026

## Contexto

F4a trae cinco formatos (`.rastro`, GraphML, CSV, tablas con asistente y `.mtgx`) y vendrán más. Leer ficheros
ajenos es la zona de más riesgo: ZIP bomba, rutas con `..`, XXE, fórmulas en hojas de cálculo.

## Decisión

1. Cada formato es un módulo de `plugins/<paquete>/formats/`, declarado en `package.yaml` (`formats:`), con
   `@importer` (`parse(ImportSource) -> ParsedGraph`, y `@parse.preview` si pide mapeo) y/o `@exporter`
   (`write(ExportGraph) -> bytes`). Funciones puras y síncronas: ni red ni BD.
2. Las defensas viven en el SDK (`rastro_sdk.safe_io`): `open_zip`, `parse_xml` (defusedxml), `read_csv`,
   `read_xlsx` y `neutralize`. Un plugin no abre ZIP, XML ni hojas por su cuenta.
3. `rastro-sdk verify` comprueba ids con prefijo del paquete, extensiones y que lo declarado exista.
4. El núcleo solo carga el registro de formatos (`core/formats/registry.py`), valida lo que el plugin devuelve con los
   mismos esquemas que una edición manual y lo aplica.

## Consecuencias

- Añadir un formato no toca el núcleo. Un error en un plugin da una importación en `error`, no un 500.
- Un formato nuevo que necesite otra clase de fichero (p. ej. PDF) obliga a añadir antes su lector seguro al SDK.
