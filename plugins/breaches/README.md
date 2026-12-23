# breaches

Correo → filtraciones conocidas, con XposedOrNot y Have I Been Pwned (de pago, con la clave del usuario; F6b-3).

| Transform | Entrada | Salida |
|---|---|---|
| `breaches.xposedornot.email` | `rastro.EmailAddress` | `rastro.Breach` con `name`, `breach_date` (solo si la fuente da fecha completa), `breach_year` y `data_classes` |
| `breaches.hibp.email` | `rastro.EmailAddress` | `rastro.Breach` con nombre, título, dominio, fechas, nº de cuentas, clases de datos, verificada, sensible y descripción en texto plano |
| `breaches.hibp.pastes` | `rastro.EmailAddress` | `rastro.Document` con fuente, id, título, fecha y nº de correos; nunca el contenido |

- **Datos personales:** el correo viaja en claro a un tercero. `personal_data=true`: exige base jurídica y queda en
  auditoría. Disclaimer con las condiciones (gratis solo sin ingresos, atribución obligatoria, sin reventa).
- **Minimización:** solo se conservan nombre, fecha y clases de datos. Contraseñas, registros, dominio y demás campos
  se descartan antes de crear entidades; `ctx.raw` recibe solo ese resumen (su SHA-256 es el del resumen, no el de la
  respuesta de la API) con la URL de procedencia sin el correo (`…/check-email/{correo}`). El correo no se escribe en
  logs ni en errores.
- Límites: 2/s, 25/h y 100/día por IP. Cuota diaria propia (UTC): la 101.ª consulta es `source_quota` sin llamar;
  429 de la fuente también. 404 = sin filtraciones conocidas.
- Atribución obligatoria: «Datos de filtraciones de XposedOrNot (xposedornot.com)».

- **HIBP:** clave en `hibp-api-key`, nunca en URL, errores ni registros; 10/min; atribución CC BY 4.0 a Have I Been Pwned. Ningún campo fuera de la lista de arriba (contraseñas, hashes) se guarda.
