# Paquete registries

Registros de empresas sin clave (F6b-1, E4). Plan: el plan interno de F6b-1; fuentes: `docs/fuentes.md` (22a, 22b, 20 y 21).

| Transform | Entrada → salida | Fuente | Datos personales |
|---|---|---|---|
| `registries.gleif.organization` | Organización/Empresa → LEI y estado, Dirección, matriz directa y última | GLEIF (CC0) | no |
| `registries.sec.organization` | Organización/Empresa → CIK, tickers, SIC y últimas 20 presentaciones | SEC EDGAR + conjunto `sec_tickers` | no |
| `registries.wikidata.organization` | Organización/Empresa → identificadores, matriz y filiales | Wikidata SPARQL (CC0) | no |
| `registries.wikidata.person` | Persona pública → identificadores y cargos con fechas | Wikidata SPARQL (CC0) | **sí** |
| `registries.borme.company` | Empresa → Personas y sociedades nombradas (con fecha y provincia) y `borme_acts` | Conjunto `borme` | **sí** |

Todos vienen desactivados (`active=False`) y sin clave. SEC y Wikidata exigen `RASTRO_CONTACT_EMAIL`
(`user_agent: contact`): sin él, el núcleo falla antes de la petición.

## Conjuntos de datos

- `registries.sec_tickers` (snapshot, 24 h): `company_tickers.json` agrupado por CIK.
- `registries.borme` (daily): **apagado por defecto** (Q1 del plan) hasta que el admin lo enciende en
  «Conjuntos de datos»: guarda los nombres de administradores de todas las sociedades publicadas.
  `urls_for_day` pide el sumario del BOE (la API exige `Accept: application/xml` o `application/json`) y saca los XML de la
  sección A por provincia; `parse` da un registro por anuncio (`key` `<boletín>/<número>`, `name` la sociedad, `data` con los
  actos, fecha, provincia y enlaces). Atribución obligatoria: «Fuente de los datos: Agencia Estatal Boletín Oficial del Estado».
  El resultado no es oficial: solo lo es el PDF del BOE.

## El analizador del BORME

`datasets/borme_parse.py` es una función pura (`parse_announcement(título, párrafo)`): separa el párrafo en actos por sus
encabezados (`Nombramientos`, `Ceses/Dimisiones`, `Reelecciones`, `Revocaciones`, `Constitución`…), lee los pares
`Cargo: NOMBRE;NOMBRE`, `Representan:` para las sociedades administradoras y los datos registrales. Lo que no entiende queda
como acto `other` con su texto (≤ 1.000 caracteres). `borme_roles.py` guarda el vocabulario. Las pruebas usan XML de cinco
provincias y cuatro años con la estructura real del BOE (`tests/fixtures/borme/`, con su atribución; los nombres de personas
físicas están sustituidos por inventados).

```bash
uv run rastro-sdk verify plugins/registries
uv run pytest plugins/registries -q
```

## Companies House (Reino Unido, clave gratuita, F6b-2)

| Transform | Entrada | Salida |
|---|---|---|
| `registries.companieshouse.company` | empresa (número o nombre) | por número: estado, tipo, fecha y `rastro.Address` del domicilio social; por nombre: hasta 50 candidatas con su número |
| `registries.companieshouse.officers` | empresa (número, o propiedad `company_number`) | `rastro.Person` / `rastro.Organization` con el cargo y las fechas (`personal_data`) |
| `registries.companieshouse.psc` | ídem | titulares reales (PSC) como `rastro.Person` / `rastro.Organization` (`personal_data`) |

- Basic con la clave como usuario, en cabecera. Una petición por transform. Nunca se guardan las direcciones de las
  personas, solo nombre, nacionalidad, país de residencia y mes y año de nacimiento.
