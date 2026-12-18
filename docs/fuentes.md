# Fuentes de datos

Condiciones de uso de cada fuente, comprobadas en su documentación oficial (F2-12 y PROMPT §6.8). Rastro es una herramienta self-hosted de uso personal y no comercial (SYSTEM_DESIGN §7). Si una fuente cambia sus condiciones, se actualiza esta tabla y se avisa antes de seguir usándola.

Leídas el 18/12/2026.

## Transforms 1–6 (F2): sin clave

| Fuente | Acceso | Límites | Licencia y uso | Etiqueta que respetamos | Estado | Variable de entorno | Situación |
|---|---|---|---|---|---|---|---|
| DNS público (Cloudflare 1.1.1.1), registros A, AAAA, MX, NS, TXT, CNAME, SOA y PTR | Sin clave | No publica límites | Solo hay compromisos de privacidad: la IP de origen se trunca y los registros se borran en 25 h | Límite propio de 20 consultas/s; resolver configurable | Activo | — | Pendiente de implementar |
| RDAP (bootstrap de IANA y servidores de cada registro) | Sin clave | El bootstrap no publica límites; cada registro aplica los suyos y puede responder 429 | Cada registro tiene sus términos de uso. ARIN pide aceptar sus términos de RDAP/Whois al usarlo. Los datos del titular o del contacto pueden ser personales, en dominios y en IP: los dos transforms RDAP se marcan `personal_data=true` (decisión del 18/12/2026) | Respetar 429 y `Retry-After`; caché de 24 h | Activo | — | Pendiente de implementar |
| crt.sh (Sectigo) | Sin clave | No publica límites | Sin términos publicados en el sitio | Timeout de 60 s, reintentos con espera creciente y caché larga | **Inestable**: la web respondió 502 dos veces al consultarla, y su foro recoge caídas frecuentes y una renovación en curso | — | Pendiente de implementar |
| Shodan InternetDB | Sin clave ni cuenta | No publica límites; los datos se actualizan una vez por semana | Gratis para uso **no comercial**; el comercial pide licencia enterprise. Compatible con el uso personal de Rastro | Sin requisitos | Activo | — | Pendiente de implementar |
| RIPEstat Data API | Sin clave | Sin límite de peticiones, pero pide registrarse si se hacen más de 1.000 al día de forma regular; máximo 8 peticiones simultáneas por IP | Uso para análisis de red, monitorización, depuración e investigación. Prohíbe redistribuir o reempaquetar los datos y el uso comercial sin permiso escrito. Los términos pueden cambiar sin aviso | Parámetro `sourceapp=rastro`, solo HTTPS, como mucho 8 peticiones a la vez y comprobar `data_call_status` de cada llamada | Activo; cada llamada puede quedar obsoleta | — | Pendiente de implementar |

## Huecos que siguen abiertos

- **crt.sh:** no se pudo leer el sitio porque respondió 502. Hay que volver a comprobarlo al implementarlo y, si sigue caído, valorar una alternativa.
- **RDAP:** falta leer los términos de uso de ARIN (https://www.arin.net/resources/registry/whois/tou/) y la documentación de RDAP de RIPE.
- **Shodan:** su página legal (shodan.io/legal) da 404; la condición de uso no comercial sale de la propia página de InternetDB.

## Fuentes oficiales consultadas

- https://internetdb.shodan.io/
- https://stat.ripe.net/docs/data_api
- https://www.ripe.net/about-us/legal/ripestat-service-terms-and-conditions/
- https://groups.google.com/g/crtsh
- https://data.iana.org/rdap/
- https://www.arin.net/resources/registry/whois/rdap/
- https://developers.cloudflare.com/1.1.1.1/privacy/public-dns-resolver/
