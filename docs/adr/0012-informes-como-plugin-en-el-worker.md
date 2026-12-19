# ADR 0012 — El informe es un plugin que corre en el worker; la imagen la dibuja el navegador

- Estado: aceptada (plan de F4b aprobado por el usuario el 19/12/2026)
- Fecha: 19/12/2026

## Contexto

F4b pide informes PDF y DOCX de un grafo (portada del caso, resumen, imagen, tablas, notas, marcadores y anexo de
procedencia) y la imagen del grafo en PNG y SVG. Un PDF de 2.000 entidades tarda ~28 s en componerse, y el motor de
PDF interpreta HTML y CSS: con datos de terceros es una superficie de ataque (recursos externos, `file://`).

## Decisión

1. **El informe es un plugin** (`@report_writer` en `rastro_sdk.reports`, carpeta `reports/` del paquete, declarado en
   `reports:` del manifiesto). El núcleo solo reúne un `ReportData` congelado y llama al generador. `core` trae
   `core.pdf` (WeasyPrint + Jinja con autoescape) y `core.docx` (python-docx).
2. **Se genera en el worker** (`run_report`), con 300 s como mucho y uno a la vez por usuario, como las
   importaciones (ADR 0011): la API no se bloquea. El fichero queda en `report_jobs`, se descarga una vez y se borra.
3. **La imagen la dibuja el navegador**, que es quien sabe qué se ve (filtros, colecciones, «Ver por»). Para el
   informe, el navegador manda un PNG y el servidor lo valida y recodifica antes de usarlo.
4. **Sin red ni disco al componer:** el `URLFetcher` de WeasyPrint solo admite `data:`.
5. Se evaluó `@sigma/export-image`; el PNG se pinta con un render propio en Canvas 2D a partir de la misma escena que
   el SVG: sin el tope de textura de WebGL, «grafo entero» sin mover la cámara y los dos formatos sacan lo mismo.

## Consecuencias

- La imagen común de api y worker lleva Pango y fuentes DejaVu (WeasyPrint).
- El tope de 2.000 entidades por informe deja fuera grafos grandes: se propone una selección o CSV.
- Un tercero puede añadir formatos de informe sin tocar el núcleo.
