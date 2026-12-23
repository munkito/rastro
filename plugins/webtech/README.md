# webtech

Tecnologías de un sitio web (F6b-2, plan interno de F6b-2, D5). Activado por defecto.

| Transform | Entrada | Salida | Activo | Clave |
|---|---|---|---|---|
| `webtech.wappalyzer.website` | `rastro.Website`, `rastro.Domain`, `rastro.URL` | `rastro.Technology` (≤ 50) | **sí**: pide la portada del sitio | no |
| `webtech.builtwith.domain` | `rastro.Domain`, `rastro.Website` | `rastro.Technology` (≤ 50) | no: pregunta a BuiltWith | sí, de pago (`builtwith`) |

`rastro.Technology`: `technology` (nombre y versión, si la hay), `name`, `version`, `categories`, `confidence`
(0–100) y `website` (la web de la tecnología, solo con Wappalyzer).

## Wappalyzer con huellas abiertas

- **Atribución:** huellas de [enthec/webappanalyzer](https://github.com/enthec/webappanalyzer), la continuación
  abierta de las de Wappalyzer, con licencia **GPL-3.0**. No se copian a este repositorio (MIT): se descargan de
  GitHub cada 7 días como conjuntos de datos (`webtech.fingerprints`, de `_` a `q` más las categorías, y
  `webtech.fingerprints_rz`, de `r` a `z`; un conjunto admite como mucho 20 URL). La atribución va en la fuente
  (`sources[].attribution`) y por tanto en la procedencia de cada resultado. Las huellas de `tests/fixtures/` son
  inventadas.
- **Petición:** una GET de la portada (más su `robots.txt`, que se respeta en cada salto; 5 redirecciones como mucho),
  por el cliente común (`ctx.http`, anti-SSRF). Se leen 256 KiB de la página como mucho. Sin JavaScript: lo que
  Wappalyzer solo ve ejecutando la página (`js`, `dom`, `xhr`, `dns`) no se detecta.
- **Comparación:** cabeceras, cookies, `meta`, HTML, `script src` y URL, con las etiquetas `version` (`\1` y la forma
  ternaria `\1?a:b`) y `confidence`. `requires` descarta lo que pide otra tecnología ausente; `implies` añade las
  implicadas (como mucho 3 saltos, con la confianza menor).
- **ReDoS:** las expresiones son de un tercero. Se evalúan con **RE2** (`google-re2`, ya dependencia del SDK): tiempo
  lineal, sin retroceso. Lo que RE2 no admite (referencias hacia atrás, anticipación y retrospección: unas 12 de unas
  7.000 expresiones el 23/12/2026) se descarta al analizar el conjunto y otra vez al cargarlo. Además: 1.000 caracteres
  por expresión, 1 MiB de programa compilado, caché de compilación acotada, tope de entrada (256 KiB de HTML, 8 KiB
  por cabecera, cookie o `meta`; 100 cabeceras, 50 cookies, 200 `meta` y 200 scripts) y plazo total de comparación de
  10 s (al agotarlo, resultado parcial con aviso).
- **Almacén:** el lector de conjuntos solo da `get(clave)`, así que las huellas van en trozos `fp:NNNN` de menos de
  16 KiB con un `index`; el transform los lee una vez por generación y proceso.

## BuiltWith

- Domain API `v27` (`https://api.builtwith.com/v27/api.json?LOOKUP=<dominio>`), con la clave en la cabecera
  `Authorization: API <clave>` (nunca en la URL) y `NOPII`, `NOMETA`, `NOATTR` y `HIDEDL`: sin nombres, correos ni
  metadatos de la empresa. La Free API (`free1`) solo da recuentos por grupo, sin nombres de tecnologías.
- De pago: 1 crédito por consulta; 10 peticiones/s y 8 a la vez (429 al pasarse). 402 y 429 son cuota agotada.
- Términos: los datos pueden usarse en un producto propio; prohibido revenderlos como conjunto o rehacer su base.
- Validación de la clave (`key_check`): `GET /usagev2/api.json?KEY=…`, que según su documentación no gasta créditos.
- **Sin verificar en real** (no hay clave): los estados que da una clave mala o sin créditos (se tratan 401/403 como
  rechazada y los `Errors` del JSON se muestran solo con su código, nunca con su texto) y si `usagev2` acepta la
  cabecera en vez del parámetro.
