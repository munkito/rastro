# people

Personas a partir de un usuario de GitHub o de un correo (Gravatar). Plan interno de F6b-3 (D1, D2 y §4).

| Transform | Entrada | Salida |
|---|---|---|
| `people.github.username` | `rastro.Username` / `rastro.Alias` | la propia entidad con sus propiedades, `rastro.Person`, `rastro.Website`, `rastro.Organization`, `rastro.Location`, `rastro.SocialProfile` |
| `people.github.commit_emails` | `rastro.Username` | `rastro.EmailAddress` (propiedad `seen_in`: `owner/repo`) |
| `people.gravatar.email` | `rastro.EmailAddress` | `rastro.Person`, `rastro.SocialProfile`, `rastro.Location` |

- **Datos personales:** los tres son `personal_data=true` y `active=false`: piden base jurídica, quedan en auditoría y llevan
  `disclaimer` con lo que sale, a quién y dónde está el proveedor (GitHub y Gravatar, EE. UU.).
- **Claves opcionales** (`optional_api_key`): funcionan sin ellas; el token de GitHub (5.000/h en vez de 60/h) y la clave de
  Gravatar (1.000/h en vez de 100/h) solo suben el límite. Van únicamente en `Authorization: Bearer`, nunca en la URL, el log,
  los errores ni las propiedades. GitHub comprueba el token con `GET /rate_limit` (no gasta cuota); Gravatar no tiene endpoint
  para comprobarla, así que no declara `key_check`.
- **Minimización** (lista blanca; lo demás se descarta antes de crear entidades y de `ctx.raw`):
  - GitHub, perfil: login, nombre, empresa, blog (https), ubicación (texto), fechas, contadores y bio recortada a 300.
    Nunca el correo del perfil, `hireable` ni `twitter_username`.
  - GitHub, correos: autor de commits de repos propios que no son forks (5 como mucho, los de push más reciente), hasta 20
    correos distintos en minúsculas, sin `noreply`, sin mensajes ni correos de otros autores.
  - Gravatar: nombre visible, URL del perfil y del avatar (propiedades de la persona), ubicación, cargo, empresa, pronombres,
    descripción recortada a 300 y cuentas verificadas con URL https. Nunca `contact_info`, `payments`, `links`, galería ni
    nombre y apellidos. Solo sale a Gravatar el SHA-256 del correo y la procedencia usa `…/profiles/{sha256}`.
- Texto limpio de caracteres de control, bidi y de ancho cero; solo URL https sin credenciales; respuestas de hasta 1 MiB.
