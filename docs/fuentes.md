# Fuentes de datos

Condiciones de uso de cada fuente, comprobadas en su documentación oficial (F2-12 y PROMPT §6.8). Rastro es una herramienta self-hosted de uso personal y no comercial (SYSTEM_DESIGN §7). Si una fuente cambia sus condiciones, se actualiza esta tabla y se avisa antes de seguir usándola.

Leídas el 18/12/2026.

## Transforms 1–6 (F2): sin clave

| Fuente | Acceso | Límites | Licencia y uso | Etiqueta que respetamos | Estado | Variable de entorno | Situación |
|---|---|---|---|---|---|---|---|
| DNS público (Cloudflare 1.1.1.1), registros A, AAAA, MX, NS, TXT, CNAME, SOA y PTR | Sin clave | No publica límites | Solo hay compromisos de privacidad: la IP de origen se trunca y los registros se borran en 25 h | Límite propio de 20 consultas/s; resolver configurable | Activo | — | Implementado por DNS sobre HTTPS: `core.dns.*` (A, AAAA, MX, NS, TXT, CNAME, SOA) y `core.dns.ip_to_dnsname` (PTR) |
| RDAP (bootstrap de IANA y servidores de cada registro) | Sin clave | El bootstrap no publica límites; cada registro aplica los suyos y puede responder 429 | Cada registro tiene sus términos de uso. ARIN pide aceptar sus términos de RDAP/Whois al usarlo. Los datos del titular o del contacto pueden ser personales, en dominios y en IP: los dos transforms RDAP se marcan `personal_data=true` (decisión del 18/12/2026) | Respetar 429 y `Retry-After`; caché de 24 h | Activo | — | Implementado: `core.rdap.domain` y `core.rdap.ip`, con disclaimer que resume los términos |
| crt.sh (Sectigo) | Sin clave | No publica límites | Sin términos publicados en el sitio | Timeout de 60 s, reintentos con espera creciente y caché larga | **Inestable**: la web respondió 502 dos veces al consultarla, y su foro recoge caídas frecuentes y una renovación en curso | — | Implementado: `core.crtsh.domain_to_subdomains` (timeout 60 s, caché 7 días, 1 petición/s) |
| Shodan InternetDB | Sin clave ni cuenta | No publica límites; los datos se actualizan una vez por semana | Gratis para uso **no comercial**; el comercial pide licencia enterprise. Compatible con el uso personal de Rastro | Sin requisitos | Activo | — | Implementado: `core.internetdb.ip` (1 petición/s) |
| RIPEstat Data API | Sin clave | Sin límite de peticiones, pero pide registrarse si se hacen más de 1.000 al día de forma regular; máximo 8 peticiones simultáneas por IP | Uso para análisis de red, monitorización, depuración e investigación. Prohíbe redistribuir o reempaquetar los datos y el uso comercial sin permiso escrito. Los términos pueden cambiar sin aviso | Parámetro `sourceapp=rastro`, solo HTTPS, como mucho 8 peticiones a la vez y comprobar `data_call_status` de cada llamada | Activo; cada llamada puede quedar obsoleta | — | Implementado: `core.ripestat.ip_to_as` y `core.ripestat.as_to_netblocks` (4 peticiones/s) |

## Previstas: correo → filtraciones (F6b, aprobado el 19/12/2026)

| Fuente | Acceso | Licencia y uso | Estado | Situación |
|---|---|---|---|---|
| XposedOrNot | API gratuita, según el usuario; **pendiente de verificar** acceso, límites y términos en su documentación oficial | Por verificar | Activada por defecto cuando se implemente | No implementada (F6b) |
| Have I Been Pwned | Suscripción de pago con clave de API, que contrata el usuario y se introduce con `scripts/credenciales.py` o con la administración | Por verificar en su documentación oficial (términos y límites de la suscripción) | Desactivada hasta que haya clave | No implementada (F6b) |

Las dos se tratan con `personal_data=true`. El resultado solo guarda el nombre de cada filtración y sus fechas, y
cada consulta se audita. Correo → dominio (F6) es local y no tiene fuente externa.

## Previstas: añadidas por el usuario (F6b, 19/12/2026)

Nada de esta tabla está verificado todavía: las condiciones, cuotas y licencias se leen en la documentación oficial de
cada fuente al implementarla. «Activo» significa que contacta con el objetivo y deja rastro en sus registros.

| Fuente | Qué aporta | Activo | Datos personales | A vigilar |
|---|---|---|---|---|
| WHOIS inverso (ViewDNS y/o WhoisXML API) | Correo o titular → otros dominios registrados | No | Sí, al buscar por correo o titular | Las dos son de pago o con cuota muy baja |
| SecurityTrails | DNS histórico, subdominios y WHOIS histórico | No | No | El plan gratuito se ha recortado varias veces |
| GitHub (API) | Usuario → perfil, repositorios y correos de los commits | No | Sí | Límite de la API sin y con token |
| Gravatar | Correo → perfil público (hash del correo) | No | Sí | — |
| FOFA | Buscador de servicios expuestos | No | No | **Jurisdicción china**: se envían los indicadores de la investigación a un tercero en China. Desactivada por defecto |
| ZoomEye | Buscador de servicios expuestos | No | No | **Jurisdicción china**, como FOFA. Desactivada por defecto |
| Netlas | Servicios, DNS y WHOIS | No | No | Cuota diaria del plan gratuito |
| Criminal IP | Servicios y reputación de IP y dominio | No | No | Cuota mensual del plan gratuito |
| BinaryEdge | Servicios expuestos | No | No | **Comprobar si sigue ofreciendo API pública**: puede haber cerrado o cambiado de dueño. Si no, se sustituye por LeakIX o Netlas |
| LeakIX | Servicios expuestos y fugas de configuración | No | Puede haberlos en las fugas | Minimizar: solo el tipo de fuga y la fecha |
| BuiltWith | Tecnologías de una web (desde su base de datos) | No | No | La API gratuita es muy limitada |
| Wappalyzer | Tecnologías de una web | **Sí** si se analiza la web en directo | No | La API oficial es de pago; la alternativa es el análisis local, que es activo |
| Hunter.io | Dominio → correos y personas; verificación de correo | No | Sí | Plan gratuito con cuota mensual baja |

## Condiciones leídas al implementar (18/12/2026)

- **ARIN** (términos de Whois, que se aplican también a RDAP): solo para fines técnicos u operativos de Internet (enrutamiento, coordinación entre operadores, investigación de redes, tratamiento de abusos); cualquier otro uso pide permiso escrito. Prohíbe el uso comercial o de marketing y republicar o revender los datos. No publica límites de peticiones.
- **RIPE Database** (política de uso aceptable, también para RDAP): sin límite de consultas con uso razonable; como mucho 1.000 registros con datos personales por IP cada 24 h y 3 conexiones simultáneas; no se puede copiar una parte significativa de la base de datos.
- **crt.sh**: el sitio volvió a responder 502 y 404; no hay términos ni límites publicados (tampoco en github.com/crtsh). Se limita a 1 petición por segundo con caché de una semana.

## Huecos que siguen abiertos

- **ARIN:** su lista de usos permitidos es cerrada. Una investigación OSINT personal encaja en «tratamiento de abusos» o «investigación» solo si se usa para eso.
- **Shodan:** su página legal (shodan.io/legal) da 404; la condición de uso no comercial sale de la propia página de InternetDB.

## Fuentes oficiales consultadas

- https://internetdb.shodan.io/
- https://stat.ripe.net/docs/data_api
- https://www.ripe.net/about-us/legal/ripestat-service-terms-and-conditions/
- https://groups.google.com/g/crtsh
- https://data.iana.org/rdap/
- https://www.arin.net/resources/registry/whois/rdap/
- https://developers.cloudflare.com/1.1.1.1/privacy/public-dns-resolver/
- https://www.arin.net/resources/registry/whois/tou/
- https://docs.db.ripe.net/RIPE-Database-Acceptable-Use-Policy/
- https://docs.db.ripe.net/How-to-Query-the-RIPE-Database/Registration-Data-Access-Protocol/
