# ADR 0018 — Detalle por tipo de entidad declarado por los paquetes (`entity_details`)

- **Estado:** aceptada (23/12/2026, F6c · E1). Decisión de Claude; revisable. Plan interno de F6c, D1, D4 y D5.
- **Contexto:** el panel de detalle de F6c tiene que enseñar, por tipo (Dominio, IP, AS, Correo, Persona y
  Organización), lo que ya trajeron los transforms. Cada fuente lo guarda a su manera: como propiedades de la entidad
  (`abuse_confidence_score`, `vt_registrar`…) o como vecinas con una etiqueta (TXT, NS, Port…). Si el núcleo
  supiera qué escribe cada fuente, rompería la regla de plugins (CLAUDE.md, regla 7). El panel no puede lanzar
  consultas al abrirse (F6c-01) y, para «Consultar esta entidad», necesita saber qué transforms traen cada dato y si
  el usuario tiene su clave.
- **Decisión:**
  1. **Contrato.** `package.yaml` gana `entity_details` (opcional): una lista de `{type, facts}`, con como mucho 100
     entradas y 50 datos por entrada. Cada dato (`fact`) lleva `id` (único en el paquete para su tipo), `label`,
     `label_en`, `format` (`text`, `number`, `date`, `bool`, `url` o `list`), `from` (transforms que lo traen, como
     mucho 20) y **una sola** de estas clases:
     - `property`: lista de propiedades; vale la primera que tenga valor;
     - `neighbors`: `types` de las vecinas y, opcionales, `labels` (etiqueta del enlace) y `match`; `show` es
       `count`, `list` (con `max` entre 1 y 50), `exists` o `min_max`. `min_max` exige `property` (de ella sale el
       mínimo) y admite `property_max` (de ella sale el máximo; por defecto, `property`), pensado para el primer y
       el último certificado (`first_seen` / `last_seen`). `property_max` sin `min_max` se rechaza.
  2. **`match` seguro.** Es una expresión regular de como mucho 200 caracteres que el navegador aplica a los primeros
     512 caracteres del valor de cada vecina. Tiene que compilar con `re` de Python y quedarse en un subconjunto que
     se entiende igual en Python y en JavaScript y no retrocede de forma exponencial (`rastro_sdk.details_spec`):
     literales, `.`, anclas, clases, los escapes `\d \w \s \b` (y sus negados, `\t \n \r \f \v` y los de un
     metacarácter), grupos `(…)` y `(?:…)`, `|` y cuantificadores simples con límites de 512 como mucho. Se rechazan
     referencias hacia atrás, anticipación y retrospección, grupos con nombre y modificadores, cuantificadores
     posesivos o dobles y **cuantificadores anidados** (un grupo que se repite no lleva dentro otro cuantificador ni
     una alternativa, ni siquiera un número fijo de veces: `(a+)+`, `(a|aa)+`, `(.|..){40}`), clases que empiezan por `]`
     (`[]` y `[^]` se leen distinto en JavaScript). Como mucho 3 repeticiones de longitud variable y 8 alternativas en
     toda la expresión. El navegador repite la comprobación antes de compilarla (`typed/safeRegex.ts`); el `validation`
     de un tipo de un paquete instalado no se ejecuta en el navegador (lo valida solo el servidor, con RE2).
  3. **Verificador** (`rastro-sdk verify`, `verify_details.py`): el tipo y los de `neighbors.types` existen (también
     los heredados y los de los `depends`), el `id` no se repite para su tipo, cada `from` es un transform del
     paquete o de un paquete del que depende y `match` es del subconjunto. El informe cuenta los datos. La API vuelve
     a comprobar los tipos y `match` al cargar y no arranca si fallan, como con los tipos de los transforms.
  4. **Solo paquetes del despliegue.** Un paquete instalable desde la web no puede declarar `entity_details` (422
     `package_invalid`): `match` lo evalúa el navegador de todos los usuarios, y un paquete subido no es de confianza.
  5. **API.** `GET /api/catalog/entity-details` (cualquier usuario con sesión, como el resto del catálogo) devuelve
     `{type_id: [{package, id, label, label_en, property | neighbors, format, from}]}`. Junta los datos de los
     paquetes cargados y activados. Cada tipo recibe los suyos y los de sus antepasados (lo propio primero, luego del
     padre hacia la raíz; dentro de cada tipo, en el orden de carga), sin repetir un mismo `(package, id)`. `from`
     solo lleva los transforms activados: si se apaga un transform o su paquete, desaparece de `from`; si se apaga
     el paquete del dato, desaparece el dato. Solo salen los tipos que tienen algún dato.
  6. **Clave en el listado.** `GET /api/transforms` añade `has_api_key` a cada transform: el usuario tiene la clave de
     su `requires_api_key` u `optional_api_key`, suya o de la organización (`confirm.key_sources`, como el MCP).
     Un transform que no usa clave da `false`.
  7. **Tipos TypeScript.** `gen_ts.py` genera `EntityFact`, `FactNeighbors`, `FactFormat`, `FactShow`,
     `EntityDetailsResponse` y `FACT_MATCH_WINDOW` desde las constantes del SDK.
- **Alternativas descartadas:**
  - Campos de presentación en `entity-type.schema.json`: el tipo es de `core` y los datos son de cada fuente; cada
    paquete nuevo tendría que tocar `core`.
  - Un panel escrito a mano por tipo en la web: el núcleo sabría qué guarda cada fuente.
  - Evaluar `match` con RE2 en el servidor: el panel no hace peticiones (F6c-01) y el filtro se aplica en el cliente,
    sobre el grafo ya cargado; por eso la expresión se limita en el verificador y el texto se recorta.
  - Una categoría nueva de transform «de datos»: basta con que el transform esté en algún `from`.
- **Consecuencias:** el esquema del manifiesto gana una propiedad opcional y compatible; el informe del verificador
  cuenta los datos por tipo; `has_api_key` y `optional_api_key` pasan al tipo `TransformInfo` de la web. Los datos de
  cada paquete se declaran en F6c · E3; la web los pinta en E3 y E4.
