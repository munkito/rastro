# Machines

Guía de usuario y de autor, y referencia del YAML. Describe lo que hace Rastro tras F5. Cuando una fuente no lo dice
o dos fuentes no coinciden, aparece «(por confirmar)».

Documentos relacionados: el plan interno de F5 (decisiones), [api/F5.md](api/F5.md) (API REST),
`REQUIREMENTS.md` F5-01 a F5-27, `SYSTEM_DESIGN.md` §2.13.

## Índice

1. [Qué es una machine](#1-qué-es-una-machine)
2. [Lanzar, pausar, reanudar y cancelar](#2-lanzar-pausar-reanudar-y-cancelar)
3. [Referencia del YAML](#3-referencia-del-yaml)
4. [Lenguaje de expresiones](#4-lenguaje-de-expresiones)
5. [Triggers](#5-triggers)
6. [Programaciones](#6-programaciones)
7. [Avisos y webhooks](#7-avisos-y-webhooks)
8. [Administración › Automatización](#8-administración--automatización)
9. [Solución de problemas](#9-solución-de-problemas)
10. [Las cinco machines de ejemplo](#10-las-cinco-machines-de-ejemplo)

---

## 1. Qué es una machine

Una machine es una **receta en YAML** que encadena transforms y pasos de filtrado sobre las entidades que eliges. Por
ejemplo: «dado un dominio, busca sus subdominios, resuélvelos, mira los puertos de las IP públicas y, si confirmas,
consulta el RDAP». Se ejecuta en el servidor, paso a paso, y puedes pausarla, reanudarla o cancelarla.

**Cuándo usar una**

- Haces siempre la misma secuencia de transforms sobre entidades distintas.
- Quieres que un paso decida qué entidades pasan al siguiente (filtrar por tipo, por propiedad o por IP pública).
- Quieres vigilar algo de forma periódica y que te avise de lo que aparece o desaparece (programaciones, §6).
- Quieres que un transform se lance solo cuando aparezcan entidades nuevas (triggers, §5).

Si solo necesitas un transform sobre unas entidades, usa el menú de transforms: una machine no aporta nada.

### Qué hace por dentro

- Cada paso `run` crea ejecuciones de transform **normales**: usan la caché, las cuotas, el reparto justo entre
  usuarios, la base jurídica del caso, los avisos de las fuentes, la procedencia y la auditoría de siempre.
- Una machine **corre como su autor**: quien la lanza, programa o activa el trigger. Antes de cada paso el worker
  comprueba que esa persona sigue activa, con escritura en el caso y con base jurídica válida. Si no, la ejecución
  termina en error.
- La definición se **congela al lanzar** (con su SHA-256). Editar o borrar la machine no cambia una ejecución en
  marcha.

### Machines de paquete y propias

| | De paquete | Propia |
|---|---|---|
| Identificador (`ref`) | `<paquete>.<nombre>`, por ejemplo `core.domain_footprint` | `custom.<uuid>` |
| Dónde vive | `plugins/<paquete>/machines/*.yaml` (una por fichero) o un paquete instalado | Base de datos |
| Quién la ve y la lanza | Cualquier usuario que pueda lanzar transforms | Igual: **la ven todos**, no solo su autor |
| Quién la edita o borra | Nadie: solo lectura | Su autor o un `admin` |
| Quién crea | Quien instala el paquete | `analyst` y `admin` |

- **Duplicar para editar.** Una machine de paquete no se puede cambiar. «Duplicar» crea una copia propia con el mismo
  YAML (sin la línea `id`), que sí puedes editar. Cuenta para tu límite.
- `viewer` y `auditor` ven y validan machines, pero no crean, editan, duplican ni borran (403).
- Límites: 64 KiB por YAML y 200 machines propias por usuario.
- El `id` de una machine propia es opcional y **se ignora**: el servidor usa siempre su `custom.<uuid>`. Si lo
  escribes, debe empezar por `custom.` (si no, `id_namespace`).
- Ningún paquete puede llamarse `custom` (409 `package_id_reserved` al instalarlo).
- Un paquete instalable puede traer machines. Son solo YAML (nada de código): si una no valida, se rechaza el paquete
  entero (422 `package_machine_invalid`, con los problemas por fichero).

### Página «Machines»

Enlace «Machines» en la barra superior (`/machines`). Lista las de paquete y las propias, con:

- origen («De paquete: core» o «Propia»), tipo de entrada, número de pasos y disponibilidad;
- chips de requisitos: **Clave** (gasta cuota de una clave de API), **Deja rastro** (consulta al objetivo),
  **Datos personales**, **Trigger** (declara triggers) y **Programable** (propone una programación);
- acciones: «Nueva machine», y por fila «Editar» (solo las propias), «Duplicar» y «Borrar».

Una machine **no disponible** muestra «No disponible: falta <transform>». Pasa cuando un transform de sus pasos está
deshabilitado (se puede guardar igualmente, pero no lanzar: 409 `machine_unavailable`) o ya no existe (por ejemplo,
se desinstaló su paquete: no se puede guardar).

**Borrar una propia** borra también sus triggers activados y **detiene sus programaciones** (motivo
`machine_missing`, con aviso a su autor y webhook si lo tienen). Las ejecuciones en marcha siguen.

### El editor

`/machines/<ref>`. YAML con CodeMirror (se carga al abrirlo) y validación en vivo: unos 400 ms después de dejar de
escribir se comprueba en el servidor.

- Cada error se subraya en su línea y se lista debajo («Línea 9, columna 10: …»); activar uno lleva el cursor ahí.
- «Guardar» se deshabilita con problemas. Si otra persona guardó antes, aparece «Otra persona la ha cambiado:
  recarga para ver su versión» (409 `version_conflict`).
- Teclado: `Tab` sale del editor; `Ctrl+]` y `Ctrl+[` sangran y quitan sangría.
- El editor valida **sin guardar nada**. Validar y guardar usan las mismas reglas, salvo `disabled_transform`, que
  deja guardar.

---

## 2. Lanzar, pausar, reanudar y cancelar

### Lanzar

1. Selecciona en el grafo una o varias entidades (de 1 a 1.000) del tipo de entrada de la machine.
2. Abre el **menú contextual** de las entidades. En la sección «Machines» aparecen las que aceptan la selección, con
   sus chips. No aparece si el grafo está en modo lectura.
3. Elige una. Se abre «Lanzar machine» con:
   - el nombre, la descripción y «Se ejecutará sobre N entidades»;
   - la **lista numerada de pasos** con sus chips (clave, datos personales…);
   - los **avisos de las fuentes** (disclaimers) pendientes, con la casilla «Acepto los avisos de las fuentes». Sin
     aceptarlos no se lanza (428 `disclaimer_required`);
   - si hay pasos que gastan cuota o tratan datos personales, la casilla **«Confirmo ahora los pasos que gastan cuota
     o tratan datos personales; no volverá a preguntar»**, **desmarcada por defecto**, con la lista de esos pasos.
4. «Lanzar machine».

Otras reglas al lanzar:

- Hace falta **escritura en el caso** y **base jurídica válida** (caso abierto y revisión no vencida). Se pide siempre,
  no solo con pasos de datos personales, porque es automatización sin supervisión.
- Solo **una machine activa por grafo y usuario**. Si ya tienes una, el diálogo avisa con un enlace a «Ver la
  ejecución en marcha» (409 `machine_run_active`).
- Se lanza desde el menú contextual de una o varias entidades: una machine necesita entradas, y la página
  «Machines» sirve para verlas, editarlas, duplicarlas y borrarlas.

### Confirmaciones y avisos de «gasto»

Antes de un paso que **gasta cuota de una clave** (transform con `requires_api_key`, o con clave opcional si tienes
clave de esa fuente) o que **trata datos personales**, la machine se detiene con una **pregunta implícita**
(«El siguiente paso gasta cuota de una clave de API» o «…trata datos personales»). No pregunta si:

- marcaste «Confirmo ahora…» al lanzar, o
- el paso anterior ya es un `prompt_user` (para no preguntar dos veces).

> **Pregunta doble.** Si la machine tiene un paso de datos personales y **no** marcas «Confirmo ahora…», puede
> preguntarte más de una vez: una vez por cada paso que lo requiera y no vaya precedido de un `prompt_user`. Marcar la
> casilla al lanzar evita las preguntas implícitas, pero no las que el autor escribió con `prompt_user`.

En programaciones y triggers la confirmación se pide **una vez, al crearlos o activarlos**, y queda registrada.

### El panel «Machine»

Al lanzar se abre el panel inferior, con las pestañas **«Salida»** y **«Machine»**. La cabecera muestra el nombre,
el estado, «Paso n de m», el tiempo y las acciones. Cada fila es un paso, con su número en un color propio:
«N entradas → M resultados», «N de caché» y «N con error».

- Las entidades que produce cada paso llevan un halo del color del paso mientras el panel está abierto y hasta 60 s
  después de acabar. El color nunca va solo: al pasar por un paso se resaltan sus entidades.
- Estados de la ejecución: En cola, En curso, En pausa, Esperando tu respuesta, Esperando hueco en la cola, Terminada,
  Con error y Cancelada. «Esperando hueco en la cola» pasa cuando tienes muchos transforms pendientes; sigue sola.
- Estados de un paso: Pendiente, En curso, Hecho, Sin entradas aplicables, Con error, Saltado por cancelación y
  Esperando respuesta.

### Pausar y reanudar

- **«Pausar»** es cooperativa: el paso en curso **termina** y la machine no empieza el siguiente. Verás «Se pausará
  al terminar el paso en curso».
- **«Reanudar»** vuelve a comprobar permisos y base jurídica. Si pulsas «Reanudar» antes de que la pausa haya actuado,
  solo se retira la marca de pausa.
- Pausar sirve en cola, en curso, esperando respuesta y esperando hueco; reanudar, en pausa. En otro estado, 409
  `invalid_state`.

### Cancelar

«Cancelar machine» (con confirmación: «Se cancelan sus transforms en curso») cancela las ejecuciones hijas, quita sus
jobs de la cola y cierra la machine como `cancelada`. Lo que ya se escribió en el grafo se queda (salvo que lo deshagas,
véase `delete_unselected`).

Pausar, reanudar, cancelar y responder los puede hacer **cualquiera con escritura en el caso**, no solo el autor.

### Preguntas (`prompt_user`)

Un paso `prompt_user` (o una confirmación implícita) pasa la machine a «Esperando tu respuesta» y muestra el diálogo
**«La machine espera tu respuesta»**, con el texto, el paso siguiente y el plazo («Se cancelará a las 15:40 si nadie
responde»).

- **«Continuar»** sigue con el paso siguiente. **«Detener la machine»** la cancela.
- El diálogo se abre solo para quien lanzó la machine si tiene el grafo abierto. Para los demás, la fila del paso
  muestra «Responder», y todos los casos reciben además un aviso en la campana al autor (`prompt_pending`).
- Si dos personas responden a la vez, la segunda ve «Ya respondió otra persona o el plazo terminó» (409
  `prompt_mismatch` o `prompt_expired`).
- Sin respuesta en el plazo (1 h por defecto, hasta 24 h) la machine se cancela con `prompt_timeout`.

### Deshacer un borrado

Si la machine tiene `delete_unselected`, tras ese paso la fila ofrece **«Deshacer el borrado (N entidades)»**. El
borrado es **una sola operación** y se deshace entera, con su procedencia. Solo borra lo que **creó esa misma
ejecución** y no quedó en el conjunto de trabajo: nunca la entrada, ni datos que ya estaban, ni una entidad tuya con la
que se fundió un resultado.

---

## 3. Referencia del YAML

### Claves de nivel superior

| Clave | Obligatoria | Tipo y límites |
|---|---|---|
| `id` | De paquete sí; propia no (se ignora) | `<paquete>.<nombre>`: `^[a-z][a-z0-9_]{0,31}\.[a-z0-9][a-z0-9_-]{0,63}$`, ≤ 100. Debe empezar por el paquete (`core.`) o por `custom.` |
| `display_name` | Sí | Texto, 1-128 caracteres |
| `display_name_en` | No | Texto, 1-128 |
| `description` | No | Texto, ≤ 2.000 |
| `input` | Sí | Un tipo de entidad (`rastro.Domain`) o una lista de 1 a 16 sin repetir. Deben existir en el catálogo |
| `max_entities` | No | Entero 1-10.000 (5.000 por defecto): tope de entidades tocadas por la ejecución |
| `steps` | Sí | Lista de pasos, mínimo 1. **Máximo 50 contando las ramas de `parallel`** |
| `triggers` | No | Hasta 8 (§5) |
| `schedule` | No | Cron o `null`. Es solo una **propuesta**: la programación real se crea por grafo (§6) |

Las claves desconocidas no validan. El YAML se lee con un cargador seguro: **sin alias** (`&`, `*`), anidamiento ≤ 64
y ≤ 64 KiB.

### Pasos

Cada paso tiene **exactamente una** de estas claves: `run`, `parallel`, `filter`, `select`, `bookmark`,
`delete_unselected`, `prompt_user` o `wait`.

La ejecución lleva tres conjuntos:

- **W**, el **conjunto de trabajo**: empieza con las entidades de entrada y es lo que ve el paso siguiente.
- **S**, el **alcance**: la entrada más todo lo que han creado o tocado los pasos.
- **C**, lo **creado** por la propia ejecución (entidades nuevas, no fundidas con una existente). C ⊆ S.

| Paso | Qué hace | Efecto sobre W |
|---|---|---|
| `run: <transform>` | Lanza el transform sobre las entidades de W a las que aplica (con herencia de tipos); las demás se saltan. Sin ninguna aplicable: «Sin entradas aplicables» | W pasa a ser lo que devuelve |
| `parallel: [run…]` | Varias ramas `run` a la vez, cada una sobre W | W pasa a ser la unión de lo que devuelven |
| `filter: {type?, where?}` | Se queda con lo de W que cumple el tipo (con herencia) y la expresión | W se reduce |
| `select: {type?, where?, bookmark?}` | Se queda con lo de **S** que cumple. Sirve para **volver atrás** (por ejemplo, a los dominios tras mirar sus IP) | W se redefine desde S |
| `bookmark: <color>` | Marca todo W con ese color | Sin cambio |
| `delete_unselected: true` | Borra C menos W: solo lo creado por esta ejecución | Sin cambio |
| `prompt_user: <texto>` o `{text, timeout}` | Espera tu «Continuar» o «Detener» | Sin cambio |
| `wait: <segundos>` | Espera | Sin cambio |

#### `run`

```yaml
- run: core.crtsh.domain_to_subdomains   # id: <paquete>.<fuente>.<transform>
  limit: 256                             # opcional
  settings: {include_expired: false}     # opcional
  name: Subdominios                      # opcional
```

- `run`: id de un transform instalado (`^[a-z0-9_]+\.[a-z0-9_]+\.[a-z0-9_]+$`, ≤ 200). Si no existe,
  `unknown_transform`; si está deshabilitado, `disabled_transform` (se guarda, pero no está disponible).
- `limit`: máximo de resultados **por entrada**. Solo `12`, `50`, `256`, `1000` o `10000` (`limit_invalid`). Sin
  `limit` vale **12**.
- `settings`: hasta 32 ajustes, cada uno de tipo texto, número o booleano (≤ 2.048 caracteres). Deben estar
  **declarados por el transform** (`unknown_setting`), tener el tipo correcto (`setting_type`) y no ser solo de
  administrador (`admin_only_setting`).
- `name`: etiqueta opcional, 1-100 caracteres (para qué se muestra: por confirmar).
- El **primer** `run` (o `parallel`) debe aplicar al tipo de entrada o al del `filter`/`select` previo
  (`not_applicable`).
- Más de 1.000 entradas aplicables en un paso se parten en varias ejecuciones. Con más de 2.000 aplicables el paso
  termina en `max_jobs` (nunca cabrían en tu cola).

#### `parallel`

Lista de 1 a 8 ramas; cada rama es un `run` con sus `limit`, `settings` y `name`. **No se puede anidar** otro
`parallel` (`nested_parallel`); más de 8 ramas da `too_many_branches`. Cada rama cuenta como un paso para el tope de
50. Una rama sobre entidades a las que no aplica se salta sin error.

#### `filter` y `select`

Ambos necesitan al menos una clave:

- `type`: tipo de entidad (acepta herencia: `rastro.Hash` incluye `rastro.SHA256Hash`).
- `where`: expresión (§4), de 1 a 1.000 caracteres.
- `select` admite además `bookmark`: solo las entidades con ese color de marca.

Sin `type`, `where` ni `bookmark` el paso no valida.

#### `bookmark`

Colores: `red`, `orange`, `yellow`, `green`, `blue`, `purple` (`bookmark_color`). Escribe el color en el grafo como
`machine:<ref>` (un `update_entity` por lote).

#### `delete_unselected`

Solo vale `true`. Se calcula con las entidades que crearon **las ejecuciones hijas de esta machine**, nunca con lo
que devuelve un transform, así que no toca nada tuyo. Es una operación y se deshace de una vez.

#### `prompt_user`

```yaml
- prompt_user: "¿Seguimos?"                     # forma corta
- prompt_user: {text: "¿Seguimos?", timeout: 600}   # con plazo
```

`text`: 1-500 caracteres. `timeout`: entero de **60 a 86.400 s** (1 h por defecto) (`prompt_timeout_range`).

#### `wait`

Entero de 1 a **300 s** (`wait_too_long`). La suma de todos los `wait` no pasa de **30 min** (`wait_total`).

### Triggers y programación en el YAML

```yaml
triggers:
  - when: "entity.type == 'rastro.CVE'"   # expresión
    run: core.nvd.cve                      # transform
    limit: 50                              # opcional (12, 50, 256, 1000, 10000)
schedule: '0 7 * * 1'                      # propuesta
```

- `when` es una expresión (§4). Si es exactamente `entity.type == '<tipo>'`, el tipo debe existir y el transform
  aplicar a él (`unknown_type`, `not_applicable`). Con cualquier otra expresión el transform debe aplicar
  igualmente a algún tipo; la comprobación fina no se hace (por confirmar el alcance exacto).
- Hasta **8** triggers por machine.
- `schedule` se valida como cron (§6). Declararlo no programa nada.

### Topes de ejecución (en el servidor)

| Tope | Valor | Al superarlo |
|---|---|---|
| Pasos por machine (con ramas) | 50 | No valida (`too_many_steps`) |
| Ramas de `parallel` | 8, sin anidar | No valida |
| `max_entities` | 5.000 por defecto, máx. 10.000 | Error `max_entities` al **acabar** el paso que lo supera (ese paso se aplica entero) |
| Jobs de transform por ejecución | 5.000 | Error `max_jobs` antes de lanzar el paso |
| Duración total, esperas y preguntas incluidas | 24 h | Error `deadline` |
| `wait` | ≤ 300 s cada uno, ≤ 30 min en total | No valida |
| Respuesta a `prompt_user` | 1 h por defecto, máx. 24 h | Se cancela (`prompt_timeout`) |
| Ejecuciones activas | 1 por grafo y usuario; 5 en total por usuario (Decidido por Claude; revisable.) | 409 `machine_run_active`; 429 `machine_runs_limit` |
| Triggers activados | 50 por usuario y 20 por grafo (Decidido por Claude; revisable.) | 429 `trigger_limit` al activar |

### Ejemplo completo anotado: «Huella de dominio»

Es `plugins/core/machines/domain_footprint.yaml`. Sin VirusTotal, así que corre sin claves.

```yaml
id: core.domain_footprint              # <paquete>.<nombre>; en una machine propia se ignora
display_name: Huella de dominio
display_name_en: Domain footprint
description: >-
  Busca los subdominios que aparecen en certificados, resuelve sus direcciones, mira qué puertos
  y vulnerabilidades tienen las IP públicas y, si lo confirmas, consulta el RDAP del dominio.
input: rastro.Domain                   # tipo de entrada (o una lista de tipos)
# max_entities: 5000                   # valor por defecto
steps:
  # 1. Subdominios por certificados. W = lo que devuelve (DNSName).
  - run: core.crtsh.domain_to_subdomains
    limit: 256

  # 2. select mira en S (todo lo tocado): vuelve a incluir el dominio de entrada.
  - select: {type: rastro.DNSName}

  # 3. Tres transforms a la vez sobre W. W = la unión de sus resultados.
  - parallel:
      - run: core.dns.domain_to_ipv4
      - run: core.dns.domain_to_mx
      - run: core.dns.domain_to_ns

  # 4. Solo IPv4 públicas o reservadas: no se consulta a terceros por IP internas.
  - filter: {type: rastro.IPv4Address, where: "entity.ip_scope in ['public', 'reserved']"}

  # 5. Puertos y CVE de cada IP (InternetDB).
  - run: core.internetdb.ip

  # 6. Pregunta explícita. El RDAP trae contactos (datos personales), y como el paso 8 va
  #    precedido de este prompt_user, no hay además pregunta implícita.
  - prompt_user:
      text: "¿Consultar el RDAP del dominio? Trae contactos del registro, que pueden ser datos personales."
      timeout: 3600                    # 60 a 86400 s

  # 7. Volver al dominio original (select mira en S, no solo en W).
  - select: {type: rastro.Domain}

  # 8. RDAP del dominio.
  - run: core.rdap.domain
```

Con VirusTotal tras InternetDB se añadiría, por ejemplo, un paso de reputación. Este fragmento **no está en el
repositorio como fichero**; es una ilustración (el transform y la propiedad existen):

```yaml
  - run: core.internetdb.ip
  - run: core.virustotal.ip            # exige tu clave de VirusTotal: pedirá confirmación
  - filter: {where: "properties.vt_malicious > 0"}
  - bookmark: red
```


---

## 4. Lenguaje de expresiones

Se usa en `where` (de `filter` y `select`) y en `when` de los triggers. Es un lenguaje **propio y cerrado**:
nunca se ejecuta código, no hay funciones ni variables. Un error de sintaxis se marca en la línea del YAML, con su
columna.

### Gramática

```
expr    := or
or      := and ("or" and)*
and     := not ("and" not)*
not     := "not" not | cmp
cmp     := term (op term)?
op      := "==" | "!=" | "<" | "<=" | ">" | ">=" | "in" | "contains" | "startswith" | "endswith" | "matches"
term    := literal | ruta | lista | "(" expr ")"
literal := 'texto' | "texto" | número | true | false | null
lista   := "[" literal ("," literal)* "]"
```

- Precedencia: `not` > `and` > `or`. Usa paréntesis para aclarar.
- Las palabras clave van **en minúscula** (`and`, `or`, `not`, `in`, `true`, `false`, `null`).
- Textos con comillas simples o dobles. Escapes: `\'`, `\"` y `\\`; cualquier otra barra se queda tal cual, para
  escribir `'^\d+$'` sin doblarla.
- Números enteros o decimales, también negativos (`-1.5`).
- Las listas solo admiten **literales** (no rutas ni listas anidadas), hasta 64 elementos.
- `==` con tipos distintos da `false`; `1` y `1.0` son iguales; un booleano no es un número.

### Campos disponibles

| Ruta | Valor |
|---|---|
| `value` | El valor de la entidad, como texto |
| `entity.type` | El id del tipo (`rastro.IPv4Address`). Es el tipo exacto, **sin herencia** (por confirmar: el `type` de `filter`/`select` sí hereda) |
| `entity.bookmark` | El color de marca (`red`…) o `null` |
| `entity.ip_scope` | Si `value` es una IP: `public`, `private`, `loopback`, `link_local`, `reserved` o `multicast`; si no, `null` |
| `properties.<nombre>` | La propiedad de la entidad. El nombre es un identificador sin puntos (letras, dígitos y `_`) |

Notas sobre `ip_scope`:

- `private` es 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 y fc00::/7.
- `reserved` es toda IP no global que no sea de los otros grupos (documentación, 240.0.0.0/4, 100.64.0.0/10…).
  Los ejemplos incluyen `reserved` a propósito: no expone nada y es lo que usan las IP de prueba.
- Una IPv6 «mapeada» (`::ffff:a.b.c.d`) se evalúa como su IPv4.
- Un valor con espacios, ceros a la izquierda o máscara (`10.0.0.0/8`) no es una IP: da `null`.

### Operadores

| Operador | Significado |
|---|---|
| `==`, `!=` | Igualdad. `!=` es siempre la negación de `==` |
| `<`, `<=`, `>`, `>=` | Solo entre dos números o dos textos (por punto de código). Con otros tipos o `null`: `false` |
| `in` | Con lista a la derecha: pertenencia. Con texto a la derecha: subcadena |
| `contains`, `startswith`, `endswith` | Solo con textos a ambos lados |
| `matches` | Busca un patrón. **El patrón debe ser un literal de texto** a la derecha; se evalúa con RE2 |
| `and`, `or`, `not` | Lógicos |

Semántica **total**: nunca da error al evaluar por culpa de los datos.

- Una propiedad que falta vale `null`.
- Comparar tipos distintos u ordenar con `null` da `false`.
- Un término suelto (`properties.open`) solo es verdadero si vale `true`.
- Para preguntar si una propiedad existe: `properties.x != null`.

### `matches`

- Patrón literal ≤ 512 caracteres, sintaxis RE2: **sin anticipación ni referencias hacia atrás** (`regex_unsupported`).
- Se busca en cualquier posición del texto: ancla con `^` y `$` si quieres coincidencia completa.
- Hay un tope de «tamaño estimado» de patrones por expresión, de 2.000 (`regex_too_complex`): un patrón como
  `\w{1000}` repetido varias veces no valida. Acota las repeticiones.
- Un patrón no válido da `regex_invalid`; uno demasiado largo, `regex_too_long`.

### Límites

| Límite | Valor | Código |
|---|---|---|
| Caracteres por expresión | 1.000 | `expr_too_long` |
| Tokens | 256 | `expr_too_many_tokens` |
| Niveles de anidamiento (paréntesis y `not`) | 32 | `expr_too_deep` |
| Elementos de una lista | 64 | `expr_list_too_long` |
| Caracteres de un patrón `matches` | 512 | `regex_too_long` |
| Coste de patrones por expresión | 2.000 | `regex_too_complex` |
| Nodos visitados por evaluación | 2.000 | `expr_cost` (error del **paso**, al ejecutar) |
| Nodos visitados por paso `filter`/`select`, sumando todas las entidades | 1.000.000 | `expr_cost` (mismo código) |
| Propiedades leídas por un paso `filter`/`select` con `where` (solo de las que pasan tipo y bookmark) | 128 MiB de JSON | `props_too_large` (error del **paso**) |
| Propiedades leídas por barrido de un trigger | 128 MiB de JSON | el barrido se corta entre dos operaciones, como con los nodos |
| Nodos visitados por barrido de un trigger, sumando todos sus `when` | 1.000.000 | el barrido se corta entre dos operaciones y el cursor queda justo antes de la siguiente: el resto se procesa en el barrido siguiente, sin perder nada (aviso en el log `trigger.expr_budget`). La primera operación se evalúa entera aunque pase del tope |

Valores decididos por Claude; revisables.

Otros códigos: `expr_empty`, `expr_bad_char` (por ejemplo `=` suelto: usa `==`), `expr_unterminated`, `expr_number`,
`expr_syntax`, `expr_unknown_path`, `expr_list_item` (una lista con algo que no es literal) y `expr_matches_literal`.

### Trampa: la propiedad del valor siempre es texto

> **Atención.** El **valor de una entidad** es siempre texto, y la propiedad que lo guarda (la `value_property` de su
> tipo) también lo es, aunque el tipo la declare como `int`. Es el caso de `number` en `rastro.Port`. Compárala con
> textos:
>
> ```yaml
> where: "properties.number in ['21', '23', '445', '3389', '5900']"   # bien
> where: "properties.number in [3389]"       # NO coincide nunca: texto contra número
> where: "properties.number >= 1024"         # NO funciona: texto contra número da false
> ```
>
> Las demás propiedades sí conservan su tipo: las declaradas `int` o `float` se validan como números al guardarlas, y
> las no declaradas (por ejemplo `vt_malicious` o `cvss_score`, que escriben los transforms) mantienen su tipo JSON.
> Con ellas se compara como números: `properties.vt_malicious > 0`.

Por qué importa: la expresión valida y simplemente no deja pasar nada. Si un filtro «no encuentra nada» y debería,
mira en `plugins/core/entities/*.yaml` si la propiedad es la `value_property` del tipo.

No ordenes textos para comparar magnitudes: `'10' < '9'` es verdadero, porque se comparan carácter a carácter.

### Ejemplos

```yaml
# Solo IP públicas (o reservadas, que no exponen nada)
where: "entity.ip_scope in ['public', 'reserved']"

# Puertos de riesgo: el número va como texto
where: "properties.number in ['21', '23', '445', '3389', '5900']"

# Detecciones de VirusTotal (propiedad no declarada: número)
where: "properties.vt_malicious > 0"

# CVE graves
where: "properties.cvss_score >= 7"

# Nombres que suelen ser internos
where: "value matches '^(dev|test|stag|vpn|admin|mail)'"

# Combinar
where: "entity.type == 'rastro.DNSName' and not (value endswith '.example.com')"

# Entidades que aún no se han marcado
where: "entity.bookmark == null"

# La propiedad existe
where: "properties.protocol != null"
```

**Comillas en YAML.** Rodea la expresión con comillas dobles y usa comillas simples dentro, como arriba. Si el patrón
lleva barras (`\d`), en YAML las comillas dobles las interpretan como escapes: escribe la expresión entre comillas
simples de YAML (duplicando las simples internas) o como bloque `>-`.

---

## 5. Triggers

Un trigger lanza un transform **solo**, cuando aparecen entidades **nuevas** en un grafo.

### Cómo funcionan

- Se **declaran** en la machine (`triggers:`), pero **solo actúan en un grafo si alguien con escritura los activa en
  él**. Se activan desde el panel «Automatización del grafo» (pestaña «Triggers»), con un interruptor por machine.
- Corren **como quien los activó**, con sus claves y sus permisos, y con las mismas comprobaciones que una machine en
  cada disparo.
- Si algún transform del trigger gasta cuota o trata datos personales, **activarlo pide tu confirmación**, que queda
  registrada, y los avisos de las fuentes deben estar aceptados: lanza la machine a mano una vez y acéptalos.
- Disparan solo con **entidades nuevas**: las creadas después de activar. Lo que ya estaba en el grafo **nunca**
  dispara, ni al activar ni al reactivar. «Nueva» significa creada de verdad, no fundida con una existente.
- Cada barrido lee como mucho 2.000 operaciones por trigger, de 20 en 20, y se para al reunir 20.000 entidades
  nuevas: el cursor solo avanza hasta lo leído y el resto se procesa en el barrido siguiente.
- La latencia es de hasta unos 15 s: un barrido del worker lee el registro de operaciones del grafo.
- Se agrupan en una ejecución por trigger y profundidad, con hasta 1.000 entradas; `limit` del trigger (12 si no lo
  trae).

### Protección contra bucles

| Protección | Regla |
|---|---|
| **Profundidad** | Lo que crea una persona, una importación o un transform lanzado a mano tiene profundidad 0. Lo que crea la ejecución de un trigger tiene la de su entrada + 1. **Solo se dispara con profundidad < 3.** Un ciclo A → B → A se corta |
| **Sin auto-disparo** | Un trigger no se dispara sobre lo que crearon ejecuciones de **su misma machine** (la granularidad es la machine: tampoco sobre lo de otros triggers de ella) |
| **Tope por grafo y hora** | 200 entradas por hora de reloj UTC y grafo (`RASTRO_TRIGGER_MAX_PER_HOUR`, o el valor de Administración). Lo que no cabe se salta, con un aviso `trigger_throttled` **una vez por hora y grafo** |
| **Trabajo por barrido** | Cada barrido revisa como mucho 200 triggers activos, en orden estable y con un cursor que retoma donde se quedó; con los topes de activación por usuario y grafo nadie acapara los barridos. Decidido por Claude; revisable. |
| **Interruptor global** | `RASTRO_MACHINE_TRIGGERS=off` o el interruptor del `admin` apagan todos los triggers, sin reiniciar |

### Interruptor global apagado y reencendido

- Apagado, **nada dispara y ningún cursor avanza**. En el panel del grafo aparece «Un administrador ha pausado los
  triggers: se guardan los cambios, pero no se dispara ninguno».
- Al **volver a encenderlo**, cada trigger **descarta lo anterior a la última hora** y solo reanuda con lo de esa
  última hora. Avisa con `trigger_skipped` (motivo «se reanudaron tras una pausa», con el número de operaciones
  saltadas).
- Si el interruptor de la variable de entorno está apagado, manda sobre el de Administración.
- Un trigger con el cursor más de 24 h atrasado salta a lo más reciente y avisa (`trigger_skipped`, «iban
  retrasados»).

### Cuándo se desactiva solo

Un trigger se desactiva con `disabled_reason` y un aviso `trigger_disabled` a quien lo activó:

| Motivo | Causa | Qué hacer |
|---|---|---|
| `access_lost` | Quien lo activó ya no puede escribir en el caso, está desactivado o se borró | Que alguien con escritura lo **vuelva a activar** |
| `machine_missing` | La machine ya no existe | Crear de nuevo la machine y activar el trigger; si fue un error, restaurar el YAML |

Además, en cada barrido **no dispara (y el cursor avanza)** si el caso no tiene base jurídica, la machine no está
disponible o ahora pide una confirmación que el trigger no tiene (porque la machine cambió). Reactívalo con
confirmación. Lo que `create_run` rechace (cuota, falta de clave, cola llena, disclaimer) se salta y se registra.

### Errores al activar

`no_triggers` (la machine no declara ninguno), `confirmation_required` (falta confirmar; con `reasons`),
`disclaimer_required`, `machine_unavailable`, `legal_basis_required`.

---

## 6. Programaciones

Una programación ejecuta una machine sobre unas entidades de forma **periódica** y te avisa de lo que **aparece o
desaparece** entre ejecuciones. Se crea por grafo y machine, en el panel «Automatización del grafo», pestaña
«Programación» (hasta 100 por grafo). Tú eliges la machine, las entidades de entrada (seleccionadas antes en el
grafo), el cron, la zona horaria, un webhook opcional y la confirmación.

Corre como su autor. Solo su autor o un `admin` la modifican o borran.

### Cron

Cinco campos: `minuto hora día-del-mes mes día-de-la-semana`.

| Campo | Rango | Admite |
|---|---|---|
| Minuto | 0-59 | **Un solo número**. `*`, listas, rangos y pasos **no valen** |
| Hora | 0-23 | `*`, número, lista (`1,15`), rango (`1-5`), paso (`*/6`, `1-23/6`) |
| Día del mes | 1-31 | igual |
| Mes | 1-12 | igual (sin nombres: `JAN` no vale) |
| Día de la semana | 0-7 | igual; 0 y 7 son domingo; sin nombres |

- Como el minuto es un solo número, el **intervalo mínimo es de 1 hora**. `*/5 * * * *` da `cron_minute`.
- El paso solo va con `*` o con un rango (`5/2` no vale).
- Si restringes **a la vez** el día del mes y el de la semana, vale **cualquiera** de los dos (como en cron clásico).
- Una combinación que no existe nunca (30 de febrero) da `cron_never`.
- Atajos de la interfaz: «Cada día», «Cada lunes», «Cada hora». El formulario enseña las **3 próximas ejecuciones**.

Ejemplos: `0 7 * * 1` (lunes 07:00), `30 * * * *` (cada hora en el minuto 30), `0 8-18/2 * * 1-5` (laborables, cada
dos horas de 8 a 18).

### Zona horaria y cambio de hora

- Cada programación lleva su **zona IANA** (`Europe/Madrid`). La interfaz propone la del navegador; la API usa `UTC`
  si no se envía.
- Con el cambio de hora: una hora que **no existe** (salto de primavera) se **salta**, y una hora **repetida** (otoño)
  se ejecuta **una sola vez** (la primera pasada).
- En base de datos todo va en UTC; la hora de la interfaz es la de la zona elegida.

### Diff: qué avisa y qué marca

- Lo «producido» por una ejecución es su alcance S (lo que sigue en el grafo, incluido lo fundido con algo que ya
  estaba) **menos las entradas**.
- **Primera ejecución = línea base**: no marca nada ni avisa. También es línea base la primera tras cambiar la
  machine o las entradas de la programación.
- Las siguientes se comparan con la **última ejecución terminada (`done`)** de la misma programación:
  - **Nuevas**: producidas ahora y no antes → `watch_status = new`.
  - **Desaparecidas**: producidas antes y no ahora → `watch_status = gone`.
  - Ambas llevan `watch_seen_at` (fecha de la comprobación).
- Son **propiedades** de la entidad, no overlays: no pisan los tuyos, y se pueden filtrar y colorear con «Ver por».
  Se escriben con autor `machine:<ref>`.
- **Nunca se borra nada.** «Desaparecida» solo significa que esa ejecución no la volvió a producir.
- El aviso solo sale si hubo alguna nueva o desaparecida.

### Caché

Una ejecución programada **solo usa entradas de caché creadas después del final de la ejecución anterior** de su
programación. Sin esto, con la caché de 24 h, una programación horaria no vería cambios en un día. El plan escribió
«inicio» y la API y los requisitos corrigieron a «final» (con «inicio», la segunda ejecución reutilizaría la caché que
dejó la primera). Vale «final».

### Solapamiento y ejecuciones perdidas

- Si al llegar la hora **la anterior sigue activa**, o el autor tiene otra ejecución activa (programada o manual) en
  ese grafo, se **reintenta durante 1 h** (`retry_until`); pasado el plazo se **salta**, con aviso
  (`schedule_skipped`).
- Las ejecuciones **perdidas** (worker parado, interruptor apagado) **se juntan en una**: no hay un aluvión al volver.
  La siguiente se calcula desde ese momento.

### Cuándo se detiene y qué significa

La programación queda **desactivada** (`enabled: false`) con su `stopped_reason` y un aviso en la campana (y webhook,
si lo tiene):

| Motivo | Qué ha pasado | Qué hacer |
|---|---|---|
| `legal_basis` | El caso perdió la base jurídica (cerrado o revisión vencida) | Actualizar la base jurídica del caso y reanudar |
| `access_lost` | Su autor ya no tiene acceso al caso | Recrearla con una cuenta con escritura |
| `input_missing` | Falta una de las entidades de entrada | Recrearla con las entidades actuales |
| `machine_missing` | La machine se borró o su paquete se desinstaló | Restaurar la machine y recrear la programación |
| `machine_unavailable` | La machine ya no está disponible (transform deshabilitado) | Habilitar el transform y reanudar |
| `disclaimer_required` | Un transform trae un aviso de fuente que el autor no aceptó | Lanzar la machine a mano una vez y aceptarlo |
| `cron_invalid` | El cron guardado ya no valida | Corregir el cron |

La interfaz de «Programación» y la campana explican cada motivo con lo que hay que hacer.

### Confirmación y reanudar

- Crear o activar una programación pide `confirm: true` («Confirmo que esta programación se ejecutará sola, con mi
  cuenta, y gastará cuota o tratará datos personales en cada ejecución»). Cambiar la machine o activarla de nuevo la
  pide otra vez; cambiar solo la hora o el webhook, no.
- La confirmación vale para la **versión** de la machine que confirmaste. Si después alguien la edita (o se actualiza
  su paquete), en el siguiente disparo la programación deja de estar confirmada y te llega un aviso
  (`schedule_machine_changed`): la ejecución te preguntará antes de cada paso que gasta cuota o trata datos
  personales. Revisa la machine y vuelve a confirmar la programación. Con los triggers pasa lo mismo
  (`trigger_machine_changed`): lo que pida confirmación no dispara hasta que los vuelvas a activar y confirmar.
- Al lanzar a mano pasa algo parecido: si la machine cambia mientras tienes abierto el diálogo, «Lanzar» avisa de que
  ha cambiado y enseña la versión nueva para que la revises antes de volver a lanzarla.
- Los avisos de las fuentes solo los acepta su autor.
- Pausar y reanudar son botones de cada fila.

### Si borras la machine

Al borrar una machine, sus programaciones **se detienen** (`machine_missing`) con aviso a su autor y webhook si
tienen; no se borran. Borrar el grafo borra sus programaciones.

---

## 7. Avisos y webhooks

### Campana de avisos

Icono de campana en la barra superior, con el número de no leídos (se actualiza cada 60 s). Cada aviso enlaza al grafo
(y a la ejecución) y se marca como leído de uno en uno o con «Marcar todo como leído». Un aviso lleva solo ids,
recuentos y enlaces.

| Tipo | Texto que verás | Qué hacer |
|---|---|---|
| `schedule_diff` | «<machine> se ha ejecutado: N nuevas y M desaparecidas» | Abrir el grafo y filtrar por `watch_status` |
| `schedule_skipped` | «Se ha saltado una ejecución programada de <machine> porque la anterior seguía en marcha» | Mirar si la ejecución anterior se atascó (pregunta sin responder, cola llena) |
| `schedule_stopped` | «La programación de <machine> se ha detenido: <motivo>» | Ver la tabla de §6 |
| `prompt_pending` | «<machine> espera tu respuesta para seguir» | Abrir el grafo y pulsar «Continuar» o «Detener la machine» |
| `trigger_throttled` | «los triggers han llegado al tope por hora (N) y se han saltado M entradas» | Esperar a la hora siguiente; si es normal, pedir al `admin` subir el tope; si no, revisar el bucle |
| `trigger_disabled` | «Se ha desactivado el trigger de <machine>: <motivo>» | Ver la tabla de §5 y reactivarlo |
| `trigger_skipped` | «los triggers se han saltado operaciones (<motivo>)» | Informativo: se reanudaron tras una pausa o iban retrasados |
| `machine_failed` | «<machine> ha terminado con un error» | Abrir la ejecución y leer el motivo (§9) |
| `schedule_machine_changed` | «<machine> ha cambiado desde que confirmaste su programación…» | Revisar la machine y volver a confirmar la programación (§6) |
| `trigger_machine_changed` | «<machine> ha cambiado desde que activaste su trigger…» | Revisar la machine y volver a activar el trigger con confirmación |

Los avisos son para el **autor** de la machine o programación (o quien activó el trigger).

### Webhooks (solo `admin`)

Cada intento de entrega tiene un plazo total de 15 s (conexión, envío y cuerpo de la respuesta); si se pasa, `last_error` es «tiempo agotado». Un webhook recibe un `POST` firmado cuando una programación cambia o se detiene. Cada programación elige **uno o
ninguno**. El correo no está implementado (F5-22, pendiente como plugin posterior).

**Crear.** Administración › Automatización › Webhooks › «Añadir webhook»: nombre (1-64 caracteres, único) y dirección
`http` o `https` (≤ 2.048 caracteres, sin usuario ni contraseña; admite consulta, no fragmento). El servidor genera el
**secreto** y lo muestra **una sola vez**: guárdalo en ese momento («Ya lo he guardado»). Se guarda cifrado y nunca
vuelve a salir (ni en respuestas, ni en la auditoría, ni en registros).

**Rotar.** «Rotar secreto»: el anterior **deja de valer ya**. Tendrás que ponerle el nuevo a quien reciba los avisos.

**Probar.** «Probar» envía un evento `test` ya, sin reintentos, y muestra el resultado («ha funcionado (respuesta
200)» o «ha fallado: …»). Un webhook desactivado no entrega.

**Borrar.** Las programaciones que lo usaban se quedan sin webhook.

Las cabeceras de cada envío:

| Cabecera | Valor |
|---|---|
| `Content-Type` | `application/json` |
| `X-Rastro-Event` | `schedule.diff`, `schedule.skipped`, `schedule.stopped`, `schedule.machine_changed` o `test` |
| `X-Rastro-Timestamp` | Segundos Unix en que se firmó |
| `X-Rastro-Signature` | `sha256=<hex>` |

**Cuerpo** (JSON compacto con las claves ordenadas):

| Campo | Cuándo | Contenido |
|---|---|---|
| `event` | siempre | `schedule.diff`, `schedule.skipped`, `schedule.stopped`, `schedule.machine_changed` o `test` |
| `schedule_id` | programaciones | UUID |
| `graph_id` | programaciones | UUID |
| `machine_ref` | programaciones | `core.exposed_surface`… |
| `machine_run_id` | solo `schedule.diff` | UUID de la ejecución |
| `counts` | solo `schedule.diff` | `{"new": 2, "gone": 1, "produced": 40}` |
| `reason` | `schedule.stopped`, `schedule.skipped` y `schedule.machine_changed` | Motivo (§6; en `skipped`, `run_active`; en `machine_changed`, `machine_changed`) |
| `links` | `schedule.diff` (`run` y `graph`); los otros, `graph` (por confirmar) | URLs absolutas |
| `at` | siempre | Fecha ISO 8601 |

El cuerpo de `test` es solo `{"at", "event": "test", "webhook_id"}`.

```json
{"at":"2026-12-21T07:00:05Z","counts":{"gone":1,"new":2,"produced":40},
 "event":"schedule.diff","graph_id":"…","links":{"graph":"https://…/graphs/…","run":"https://…/graphs/…?machine_run=…"},
 "machine_ref":"core.exposed_surface","machine_run_id":"…","schedule_id":"…"}
```

**El cuerpo nunca contiene valores de entidades ni nombres de caso o de grafo**: solo ids, recuentos y enlaces. Para
ver qué entidades cambiaron hay que abrir el enlace, con sesión.

### Verificar la firma

La firma es el **HMAC-SHA256** del texto `"<timestamp>.<cuerpo>"`, donde `<cuerpo>` son los **bytes exactos** que
recibiste (no un JSON reserializado) y la clave son los bytes UTF-8 del secreto tal como se mostró. Rechaza también
los avisos con una marca de tiempo vieja, para evitar que alguien repita uno capturado.

```python
import hashlib
import hmac
import time

MAX_AGE = 300  # segundos; elige el que quieras, el servidor no impone ninguno


def verify(secret: str, headers: dict[str, str], body: bytes) -> bool:
    """True si la firma es válida y el aviso es reciente. `body` son los bytes sin tocar."""
    try:
        ts = int(headers["X-Rastro-Timestamp"])
        sent = headers["X-Rastro-Signature"]
    except (KeyError, ValueError):
        return False
    if abs(time.time() - ts) > MAX_AGE:
        return False  # marca vieja o del futuro: posible repetición
    if not sent.startswith("sha256="):
        return False
    signed = f"{ts}.".encode() + body
    expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    return hmac.compare_digest(sent[len("sha256="):], expected)
```

Consejos: usa `compare_digest` (no `==`), lee el cuerpo **crudo** antes de que tu framework lo interprete como JSON, y
responde `2xx` rápido.

### Entrega y reintentos

- Cada intento tiene **10 s**. Un estado `2xx` es éxito; cualquier otro (o un fallo de red) se reintenta **3 veces**
  con espera creciente: 30 s, 2 min y 10 min.
- **No se siguen redirecciones**: una 3xx cuenta como fallo («redirección no admitida»).
- La última entrega queda en la fila del webhook (estado, error corto sin la URL y fecha) y se ve en la tabla.
  Las entregas no se auditan.

### Reglas de salida (egress)

El `POST` va por el cliente anti-SSRF del servidor. Se **bloquean** las redes privadas y los destinos internos
(`169.254.169.254`, `10.0.0.5`, etc.). Para permitir un receptor interno, el operador debe añadir su red a
`RASTRO_EGRESS_ALLOW` en la configuración del servidor. El mismo ajuste vale para los transforms de servidores
remotos. Un `admin` no puede saltárselo desde la interfaz: «Las redes privadas solo se permiten si el servidor lo
autoriza».

---

## 8. Administración › Automatización

Solo para `admin`. Enlace «Automatización» en la barra superior (`/admin/automation`). Dos pestañas.

### Límites

Interruptores para todo el despliegue, con la configuración efectiva a la vista:

| Ajuste | Qué hace |
|---|---|
| **Triggers activados** | Apagado, ningún trigger dispara en ningún grafo. Ver §5 para la reanudación |
| **Programaciones activadas** | Apagado, ninguna programación se ejecuta (las perdidas se juntan en una al encender) |
| **Tope de entradas por grafo y hora** | De 1 a 10.000; vacío = el del servidor (200 por defecto) |

- Las variables de entorno **mandan** sobre estos interruptores: `RASTRO_MACHINE_TRIGGERS=off`,
  `RASTRO_MACHINE_SCHEDULES=off` y `RASTRO_TRIGGER_MAX_PER_HOUR`. Si el servidor los tiene apagados, la pantalla lo
  indica («La configuración del servidor lo tiene apagado y manda sobre este interruptor»).
- La línea «Ahora mismo» resume el valor efectivo y quién lo cambió y cuándo.
- Cada cambio queda auditado (`machine.settings_changed`, con el antes y el después). Sin cambios previos, todo está
  encendido.
- Tope del servidor: la variable `RASTRO_TRIGGER_MAX_PER_HOUR` admite hasta 100.000; desde la administración se
  puede fijar entre 1 y 10.000. Para más, se cambia la variable.

### Webhooks

La tabla de webhooks (nombre, activo, última entrega) con «Probar», «Rotar secreto» y «Borrar», y «Añadir webhook»
(véase §7). El secreto no queda en la memoria de la página al cerrar el diálogo.

---

## 9. Solución de problemas

### Errores al lanzar o controlar una ejecución

| Código (`detail`) | HTTP | Causa | Qué hacer |
|---|---|---|---|
| `forbidden` | 403 | Sin escritura en el caso (o `viewer`/`auditor`) | Pedir el rol de escritura al dueño del caso |
| `legal_basis_required` | 403 | Caso cerrado o con la revisión vencida | Actualizar la base jurídica y la fecha de revisión del caso |
| `not_found` | 404 | El grafo, la machine o la ejecución no existe, o no tienes acceso | Recargar; comprobar que la machine no se borró |
| `machine_unavailable` | 409 | Algún transform de la machine está deshabilitado o ya no existe | Pedir al `admin` que habilite el transform; la lista «falta <transform>» dice cuál |
| `machine_run_active` | 409 | Ya tienes una ejecución activa en ese grafo (`run_id` la nombra) | Termina o cancela la activa |
| `machine_runs_limit` | 429 | Ya tienes 5 ejecuciones activas en total (`limit`) | Espera a que acaben o cancela alguna. Una programación que choca con este tope reintenta durante 1 h y luego se salta |
| `trigger_limit` | 429 | Ya tienes 50 triggers activados (también al tomar el de otra persona), el grafo tiene 20 o 200 filas (`scope`, `limit`) | Desactiva alguno |
| `machine_changed` | 409 | La machine cambió desde que la revisaste al activar el trigger (trae la `definition_sha256` actual) | Revisarla y volver a activar con confirmación |
| `invalid_entity_id` | 422 | Algún id de entrada no es válido | Reseleccionar |
| `invalid_entity_count` | 422 | 0 entidades o más de 1.000 | Elegir entre 1 y 1.000 |
| `entity_not_found` | 422 | Una entidad ya no está en el grafo | Recargar y volver a elegir |
| `not_applicable` | 422 | Las entidades no son del tipo de entrada (con herencia) | Elegir entidades de ese tipo |
| `disclaimer_required` | 428 | Faltan avisos de fuentes por aceptar | Marcar «Acepto los avisos de las fuentes» |
| `invalid_state` | 409 | La acción no vale en el estado actual (pausar una ya pausada, responder dos veces…) | Recargar el estado |
| `prompt_mismatch` | 409 | La pregunta ya no es la pendiente | Recargar: alguien respondió |
| `prompt_expired` | 409 | La pregunta caducó | La machine ya se canceló (`prompt_timeout`); lanzarla de nuevo |

### Por qué terminó con error (`error.code` de la ejecución)

| Código | Causa | Qué hacer |
|---|---|---|
| `max_entities` | Se superó `max_entities` (se comprueba al **acabar** el paso, que se aplica entero) | Acotar con `limit` o `filter`, o subir `max_entities` (máx. 10.000) |
| `max_jobs` | Más de 5.000 jobs, o un paso con más de 2.000 entradas aplicables | Filtrar antes, o dividir la entrada |
| `deadline` | Pasaron 24 h (esperas y preguntas incluidas) | Responder antes a las preguntas; acortar `wait` |
| `prompt_timeout` | Nadie respondió a una pregunta a tiempo (estado `cancelada`) | Subir `timeout` en el YAML o responder antes |
| `props_too_large` | Un `filter`/`select` con `where` tendría que leer más de 128 MiB de propiedades | Filtrar antes por tipo o bookmark, o lanzar sobre menos entidades |
| `expr_cost` | Una expresión superó los 2.000 nodos al evaluarla, o un paso `filter`/`select` pasó de 1.000.000 en total | Simplificar la expresión o acortar las listas |
| `forbidden` | El autor perdió la escritura o fue desactivado | Que otra cuenta con escritura la relance |
| `legal_basis_required` | El caso se cerró o venció su revisión a mitad | Actualizar la base jurídica y relanzar |
| `transform_unavailable` | Un transform se deshabilitó a mitad | Habilitarlo y relanzar |
| `quota_exceeded` | Se agotó la cuota diaria o mensual de la clave | Esperar al reinicio de la cuota o subirla |
| `api_key_missing` | Un transform necesita una clave de API que no está configurada | Configurar la clave de esa fuente |
| `internal` | Error interno | Reintentar; si persiste, avisar al `admin` (la auditoría trae `machine.failed`) |

### Al crear o validar una machine

| Código | HTTP | Causa y solución |
|---|---|---|
| `machine_invalid` | 422 | El YAML no carga o tiene problemas bloqueantes; `problems` los lista con línea y columna |
| `too_large` | 422 | Más de 64 KiB |
| `machine_readonly` | 409 | Intentas editar o borrar una de paquete: duplícala |
| `version_conflict` | 409 | Otra persona la guardó antes: recarga y reaplica tus cambios |
| `quota_exceeded` | 409 | Ya tienes 200 machines propias (o 100 programaciones en el grafo) |
| `package_id_reserved` | 409 | Un paquete no puede llamarse `custom` |
| `package_machine_invalid` | 422 | Una machine del paquete a instalar no valida: el paquete se rechaza entero |

Códigos de problema más frecuentes en el editor:

| Código | Significado |
|---|---|
| `unknown_transform`, `disabled_transform` | El transform no existe (no guarda) o está deshabilitado (guarda, pero no disponible) |
| `unknown_type` | Tipo de entidad que no está en el catálogo |
| `not_applicable` | El primer `run` o el transform del trigger no aplica a ese tipo |
| `limit_invalid` | `limit` no es 12, 50, 256, 1000 ni 10000 |
| `unknown_setting`, `admin_only_setting`, `setting_type` | Ajuste no declarado, reservado al administrador o con tipo equivocado |
| `invalid_step` | Un paso no tiene exactamente una clave de paso |
| `too_many_steps`, `too_many_branches`, `nested_parallel` | Más de 50 pasos, más de 8 ramas o `parallel` anidado |
| `wait_too_long`, `wait_total` | `wait` > 300 s o suma > 30 min |
| `prompt_timeout_range`, `max_entities_range` | `timeout` fuera de 60-86.400 o `max_entities` fuera de 1-10.000 |
| `bookmark_color` | Color que no es uno de los seis |
| `id_namespace`, `missing_key` | El `id` no empieza por el paquete o `custom.`; falta una clave obligatoria |
| `expr_*`, `regex_*` | Errores de expresión (§4) |
| `cron_fields`, `cron_minute`, `cron_range`, `cron_syntax`, `cron_never`, `cron_timezone` | Errores del cron (§6) |

### Triggers, programaciones y webhooks

| Código | HTTP | Causa y solución |
|---|---|---|
| `no_triggers` | 422 | La machine no declara triggers |
| `confirmation_required` | 428 | Falta confirmar (gasta cuota o trata datos personales); trae `reasons` |
| `cron_invalid` | 422 | El cron no valida (el minuto debe ser un número); trae `problem` |
| `tz_invalid` | 422 | Zona horaria desconocida: usa un nombre IANA (`Europe/Madrid`) |
| `webhook_not_found` | 422 | El webhook elegido ya no existe |
| `name_taken` | 409 | Ya hay un webhook con ese nombre |
| `invalid_url` | 422 | La dirección no es `http(s)`, tiene usuario o contraseña, o pasa de 2.048 caracteres |

### Síntomas

| Síntoma | Causa probable |
|---|---|
| Un filtro por puerto «no deja pasar nada» | `number` es la propiedad del valor de `rastro.Port`, que es texto: compárala con textos (§4) |
| El trigger no dispara con lo que ya había | Es lo esperado: solo cuentan las entidades nuevas |
| El trigger no dispara con los interruptores encendidos | Mira `disabled_reason`; o no hay base jurídica; o llegó al tope por hora; o la machine pide una confirmación que no tiene |
| La programación «no ve cambios» | Primera ejecución (línea base) o cambió la machine o las entradas (otra línea base) |
| El webhook no llega | Mira «Última entrega» en Administración; si es una red privada, el operador debe permitirla en `RASTRO_EGRESS_ALLOW`; una redirección cuenta como fallo |
| La firma no coincide | Estás reserializando el JSON (usa los bytes crudos), usas un secreto antiguo tras rotar, o falta el `timestamp.` delante |
| La machine «Esperando hueco en la cola» | Tienes muchos transforms pendientes (el tope es de 2.000): sigue sola |
| La machine no avanza tras un reinicio | El barrido del worker (cada 15 s) la retoma sola; espera unos 30 s |

---

## 10. Las cinco machines de ejemplo

Están en `plugins/core/machines/` y las ven todos los usuarios. Se usan solo transforms que existen. Las tres que
filtran IP usan `entity.ip_scope in ['public', 'reserved']`.

| Machine | Entrada | Fuentes | Claves | Notas |
|---|---|---|---|---|
| `core.domain_footprint` «Huella de dominio» | `rastro.Domain` | crt.sh, DNS, Shodan InternetDB, RDAP | Ninguna | Pregunta antes del RDAP (datos personales). Es la del E2E de aceptación |
| `core.ip_pivot` «Pivotado de IP» | `rastro.IPv4Address`, `rastro.IPv6Address` | DNS, RIPEstat, Shodan InternetDB | Ninguna | Con una IPv6, la rama de InternetDB se salta |
| `core.hash_analysis` «Análisis de hash» | `rastro.Hash` (MD5, SHA-1, SHA-256…) | VirusTotal | **Sí: VirusTotal** | Pide confirmación (gasta cuota). Tiene un trigger sobre `rastro.SHA256Hash` |
| `core.cert_inventory` «Inventario de nombres en certificados» | `rastro.Domain` | crt.sh, DNS | Ninguna | Borra lo no seleccionado (solo lo creado por la ejecución; se deshace) |
| `core.exposed_surface` «Superficie expuesta (puertos + CVE)» | `rastro.Domain` | DNS, Shodan InternetDB, NVD | NVD opcional | Propone `schedule: '0 7 * * 1'`. Trigger sobre `rastro.CVE` |

### `core.domain_footprint`

1. `crt.sh` → subdominios (`limit: 256`).
2. `select` de los `DNSName` (vuelve a incluir el dominio).
3. En paralelo: IPv4, MX y NS.
4. `filter` de las IPv4 públicas o reservadas.
5. InternetDB: puertos y CVE de cada IP.
6. `prompt_user`: «¿Consultar el RDAP del dominio?…».
7. `select` del dominio y RDAP.

Si respondes «Detener la machine» en la pregunta, no queda nada de RDAP en el grafo.

### `core.ip_pivot`

1. En paralelo: nombres inversos (`ip_to_dnsname`), AS (`ip_to_as`) y puertos (InternetDB, solo IPv4).
2. `select` de los `AS` y prefijos del AS (`limit: 50`).
3. `select` de los `DNSName` y resolución a IPv4 (busca IP vecinas).
4. `filter` de IP públicas o reservadas y marca azul.

### `core.hash_analysis`

1. Reputación en VirusTotal.
2. `filter where properties.vt_malicious > 0` (propiedad no declarada: se compara como número).
3. Marca en rojo.

Necesita tu clave de VirusTotal; sin ella el paso falla con `api_key_missing`. El trigger solo actúa si alguien con
escritura lo activa en el grafo, con confirmación.

### `core.cert_inventory`

1. `crt.sh` con `include_expired: false` y `limit: 1000`.
2. `select` de `DNSName` cuyo valor empieza por `dev`, `test`, `stag`, `vpn`, `admin` o `mail`.
3. Marca en naranja; `delete_unselected` quita lo creado y no seleccionado; resuelve a IPv4.

Ningún transform devuelve hoy `rastro.Certificate`: inventaría los **nombres** de los certificados vigentes, no el
certificado como entidad.

### `core.exposed_surface`

1. DNS → IPv4; `filter` de públicas o reservadas.
2. InternetDB; `select` de los `CVE`; NVD para completarlos.
3. `filter where properties.cvss_score >= 7` y marca en rojo (propiedad no declarada: número).
4. `select` de los `Port` de riesgo: `properties.number in ['21', '23', '445', '3389', '5900']` (el número va como
   texto) y marca en naranja.

La clave de NVD es opcional (mejora el límite de peticiones). Con `schedule` propuesto, crea la programación semanal en
el grafo si quieres vigilar qué puertos y CVE aparecen o desaparecen.

---

## Qué no hace F5

- **MCP:** la herramienta `run_machine` llega en F7; F5 deja la API REST que usará (`docs/api/F5.md`, §2).
- **Correo:** el aviso por correo está pendiente.
- **Editor visual de pasos:** solo YAML.
