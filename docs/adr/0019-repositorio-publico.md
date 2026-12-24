# ADR 0019 — Licencia AGPL-3.0 y preparación para repositorio público

- **Estado:** aceptada (24/12/2026, F8 · E0). La licencia es AGPL-3.0; el resto, decisiones de Claude, revisables. Plan en
  el plan interno de F8, D8.
- **Contexto:** el repositorio es privado y se va a publicar. Publicar expone el código, el historial completo (autores,
  correos, documentos de trabajo), las capturas y los datos de prueba; y obliga a declarar una licencia compatible con
  las dependencias y con las condiciones de las fuentes a las que se conecta.
- **Decisión:**
  1. **Licencia AGPL-3.0** (`LICENSE`, texto oficial de la FSF; campo `license` en los `pyproject.toml` y en
     `apps/web/package.json`). Se declara `AGPL-3.0-only`.
     Rastro es un servicio en red: por la sección 13, la interfaz enlaza al código fuente de la versión que corre.
  2. **SDK y paquetes con Apache-2.0**: `packages/sdk-python/LICENSE`, `plugins/LICENSE` y `license: Apache-2.0` en los 15 `package.yaml` y
     en el `pyproject.toml` del SDK. Así cualquiera puede escribir paquetes propios, incluso cerrados. Comprobado que
     ni el SDK ni el código de los paquetes importan el núcleo: la única prueba de un paquete que lo hacía
     (`plugins/geo/tests/test_on_demand_rule.py`) pasa a las pruebas de la API. Los iconos Lucide conservan su ISC.
  3. **Historial publicado**: un
     repositorio nuevo con los commits reescritos (`git filter-repo`): el correo del autor pasa al noreply de GitHub y
     salen `docs/PROMPT.md` y `docs/01-analisis-maltego.md`. El repositorio privado actual no se toca. Se crea como
     privado al final de F8 y el propietario lo hace público.
  4. **Publicar lo decide y lo hace el propietario.** F8 no cambia la visibilidad del repositorio ni reescribe su historial.
  5. **Lista «Antes de publicar»** en F8-PLAN y en el informe de cierre: lo que solo el propietario puede decidir o hacer.
- **Auditoría del 24/12/2026 (solo lectura, F8 · E0):**
  - **Secretos:** gitleaks sobre todas las ramas (481 commits): 0 hallazgos. Ningún `.env` salvo `.env.example` en el
    historial. Los tokens que aparecen en pruebas y capturas son ficticios o de cuentas de prueba ya revocadas.
    trufflehog queda pendiente de que el propietario permita descargar su imagen.
  - **Binarios:** los únicos binarios son PNG de `docs/capturas/`, sin metadatos de texto.
  - **Datos personales:** el historial del repositorio de trabajo lleva el nombre y el correo del autor (dos identidades
    con el mismo correo) y el nombre de pila del propietario en comentarios y documentos. En la copia pública el autor
    es `munkito` con el correo noreply de GitHub, y ese nombre y esas notas no aparecen.
    Ninguna persona real en pruebas ni capturas: todo es sintético (`example.com`, `192.0.2.x`, «Ana Pérez García»).
    Revisadas las 79 capturas una a una: los nombres de la captura de BORME y de sanciones salen de los datos simulados
    del E2E (`scripts/e2e/stub_data/`); los tokens `rst_pat_` solo muestran su prefijo.
  - **Documentos internos:** los planes por fase, el plan general, la especificación, el análisis de referencia, el
    diario de trabajo (`interno/`) y las versiones antiguas de `CLAUDE.md` no van a la copia pública, que se regenera
    sin ellos en todo el historial; las citas y notas de trabajo de los demás ficheros se quitan con las mismas reglas
    en el historial y en el árbol. La copia lleva un `CLAUDE.md` breve para contribuidores.
  - **Licencias de dependencias:** ninguna incompatible con AGPL-3.0. Duales o débiles, compatibles: elkjs
    (EPL-2.0 o GPL-3.0), pyphen (GPL/LGPL/MPL), certifi y otros MPL-2.0; fuentes Inter y JetBrains Mono (OFL-1.1),
    iconos Lucide (ISC). Lista completa en `THIRD_PARTY_NOTICES.md`.
  - **Imagen de Redis:** `redis:7-alpine` podía resolver a 7.4 o posterior, con licencia RSALv2/SSPLv1. Se fija
    `redis:7.2-alpine`, la última BSD-3-Clause; cuando deje de recibir parches, Valkey (24/12/2026).
  - **Fuentes:** ningún manifiesto incrusta claves. La URL de la lista de sanciones de la UE lleva un `token` público
    (`token-2017` en base64) que usa la web de la Comisión; no está documentado como de uso abierto: se anota en
    `docs/fuentes.md` y se cambia en la administración (setting del conjunto). Varias fuentes son de uso no comercial o sin redistribución de
    datos: el README dice que sus condiciones las asume quien despliega.
  - **Marcas:** el nombre de la herramienta de referencia aparece solo como identificador del protocolo TRX y del
    formato `.mtgx`, en pruebas y en documentos de análisis. Ningún logo ni nombre de producto ajeno como propio. El
    README lleva una nota de no afiliación.
  - **Despliegue:** sin credenciales por defecto (las contraseñas y la clave maestra son obligatorias); solo Caddy
    publica puertos. Faltaba pasar `RASTRO_CONTACT_EMAIL` a los contenedores (corregido en F8 · E0) y avisar al exponer
    en red (README, F8 · E6).
- **Consecuencias:**
  - Quien ofrezca Rastro modificado como servicio debe publicar sus cambios. Un paquete de terceros que use
    `rastro-sdk` no queda sujeto a la AGPL (el SDK es Apache-2.0).
  - Contactos de seguridad: solo el aviso privado de GitHub; ningún correo.
  - Los workflows de GitHub Actions siguen desactivados por decisión tomada; en un repositorio público Actions es
    gratuito, por si decide reactivarlos.
