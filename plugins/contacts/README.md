# contacts

Del dominio o del titular a los correos y las personas. Tres fuentes con clave, todas de pago o con cuota baja:
los transforms vienen **apagados** hasta poner la clave en los ajustes de credenciales (F6b-3).

| Transform | Entrada | Salida | Gasto |
|---|---|---|---|
| `contacts.hunter.domain` | `rastro.Domain` | `rastro.EmailAddress` (confianza, tipo, cargo, nº de fuentes, verificación) y `rastro.Person` | 1 crédito cada 10 correos |
| `contacts.hunter.verify` | `rastro.EmailAddress` | el mismo correo con `hunter_status` y `hunter_score` | 0,5 créditos |
| `contacts.viewdns.reverse_whois` | `rastro.EmailAddress`, `rastro.Person`, `rastro.Organization` | `rastro.Domain` (alta y registrador) | 1 de las consultas de la clave |
| `contacts.whoisxml.reverse_whois` | ídem | `rastro.Domain` | 1 crédito |

- Todos son `personal_data` (piden base jurídica y quedan en auditoría) y el aviso dice qué sale, a quién y dónde
  está el proveedor: Hunter en Francia (UE), ViewDNS en Australia, WhoisXML en EE. UU.
- **Minimización:** de Hunter nunca se guarda el teléfono, el LinkedIn, el Twitter ni las URL de las fuentes
  (solo cuántas son). De ViewDNS y WhoisXML solo salen dominios válidos.
- **La clave y el término** (correo, nombre) no aparecen en la URL de procedencia, en los errores ni en el
  registro. ViewDNS pide la clave en la URL: Rastro la manda como parámetro y guarda la URL con marcadores.
- Hunter responde 202 (en curso) o 222 (reintentar): el transform lo dice y no inventa un estado.
- Solo se lee la primera página de ViewDNS y de WhoisXML; el límite del lanzamiento acota los dominios.
