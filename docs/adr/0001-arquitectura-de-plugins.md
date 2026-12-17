# ADR 0001 — Arquitectura de plugins

- Estado: aceptada
- Fecha: 17/12/2026

## Contexto

La especificación pide paquetes instalables (6.5), transforms remotos (6.6), un adaptador TRX (6.7) y decenas de fuentes con licencias distintas (6.4). Las normas del proyecto exigen además que toda funcionalidad sea un plugin con manifiesto, pruebas y un verificador de contrato común, y que se pueda activar o desactivar sin tocar el código de los demás.

## Decisión

1. El **núcleo** (`apps/api/rastro_api/core`) solo carga paquetes, define contratos y ofrece servicios comunes: auth, operaciones, fusión, auditoría, HTTP seguro, secretos, caché, cuotas y cola.
2. Un **paquete** es una carpeta con `package.yaml` (id, semver, `contract`, licencia, dependencias, fuentes, disclaimer y `enabled_by_default`), tipos de entidad, iconos, transforms y tests.
3. Los paquetes solo dependen de `rastro-sdk`, nunca de la API. Una prueba de arquitectura lo comprueba.
4. `rastro-sdk verify` es el verificador común y se ejecuta en CI sobre cada paquete (manifiesto, tipos, transforms, fuentes, tests sin red y tamaño de ficheros).
5. El estado activado o desactivado vive en BD. El worker recarga el registro de transforms al cambiar.
6. El núcleo admite la versión de contrato `1`. Un paquete con un `contract` incompatible no se carga y lo avisa en la administración.
7. En el MVP solo hay paquetes propios (`core`). La instalación desde fichero o URL, la firma opcional y los paquetes de terceros llegan en F6.

## Consecuencias

- Añadir una fuente o un transform no toca el núcleo.
- Las fuentes con licencia restringida son paquetes con `enabled_by_default: false` y un disclaimer que el admin acepta.
- El adaptador TRX (F6) es un tipo de plugin «adaptador remoto» con una interfaz común, de modo que el protocolo JSON de Maltego se añade más tarde como otro adaptador.
- Coste: hay que mantener la versión del contrato y el verificador; cada cambio de contrato es un ADR.
