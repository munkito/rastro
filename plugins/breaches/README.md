# breaches

Correo → filtraciones conocidas, con XposedOrNot.

| Transform | Entrada | Salida |
|---|---|---|
| `breaches.xposedornot.email` | `rastro.EmailAddress` | `rastro.Breach` con `name`, `breach_date` (solo si la fuente da fecha completa), `breach_year` y `data_classes` |

- **Datos personales:** el correo viaja en claro a un tercero. `personal_data=true`: exige base jurídica y queda en
  auditoría. Disclaimer con las condiciones (gratis solo sin ingresos, atribución obligatoria, sin reventa).
- **Minimización:** solo se conservan nombre, fecha y clases de datos. Contraseñas, registros, dominio y demás campos
  se descartan antes de crear entidades; `ctx.raw` recibe solo ese resumen (su SHA-256 es el del resumen, no el de la
  respuesta de la API) con la URL de procedencia sin el correo (`…/check-email/{correo}`). El correo no se escribe en
  logs ni en errores.
- Límites: 2/s, 25/h y 100/día por IP. Cuota diaria propia (UTC): la 101.ª consulta es `source_quota` sin llamar;
  429 de la fuente también. 404 = sin filtraciones conocidas.
- Atribución obligatoria: «Datos de filtraciones de XposedOrNot (xposedornot.com)».
