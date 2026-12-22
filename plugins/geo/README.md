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
