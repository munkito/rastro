# geo

Geocodificación con Nominatim (OpenStreetMap), solo bajo demanda.

| Transform | Entrada | Salida |
|---|---|---|
| `geo.nominatim.address_to_location` | `rastro.Address` | `rastro.Location` (`latitude`, `longitude`, `display_name`) |
| `geo.nominatim.location_to_address` | `rastro.Location` (propiedades o «lat, lon») | `rastro.Address` (`street`, `city`, `postal_code`) |

- Política de Nominatim: 1 petición/s para toda la instalación, caché (30 días), nada masivo ni periódico y un
  User-Agent con contacto. Por eso la fuente declara `user_agent: contact`, `rate_limits: [1/s]`, `concurrency: 1`;
  además el transform espacia por su cuenta las peticiones de un mismo proceso (≥ 1 s; si la cola pasa de 20 s rechaza en vez de esperar, y una espera cancelada devuelve su hueco) y falla antes de la petición
  si el contexto dice que falta `RASTRO_CONTACT_EMAIL`.
- **Solo a mano:** el validador de machines rechaza con `source_on_demand_only` una machine programada (`schedule`)
  con estos transforms o un trigger que los lance.
- Los dos son `personal_data` (una dirección puede identificar a una persona) y llevan disclaimer.
- Atribución obligatoria (ODbL): «Datos de geocodificación © colaboradores de OpenStreetMap».

## IPinfo Lite (clave gratuita, F6b-2)

| Transform | Entrada | Salida |
|---|---|---|
| `geo.ipinfo.ip` | `rastro.IPv4Address` / `rastro.IPv6Address` | la IP con país y continente, `rastro.Country` y `rastro.AS` |

- Solo IP públicas; el token va en la URL de la petición pero nunca en la procedencia. Datos CC BY-SA 4.0: la
  atribución a IPinfo.io es obligatoria y viaja en cada procedencia.
- **GeoLite2 (MaxMind) no está:** el núcleo no tiene todavía conjuntos de datos con clave (descarga con Basic
  `account_id:license_key`), así que no se declara.
