# Administración

Esta guía es para quien tiene el rol de administrador (y, en lo que toca a la auditoría, el de auditor).

## Usuarios y roles

En **Usuarios** se crean cuentas (nombre de usuario de 3 a 32 caracteres y contraseña inicial de al menos 12) y se
cambia el rol de cada una. Hay dos niveles de permisos:

| Rol global | Puede |
|---|---|
| Administrador | Todo: usuarios, paquetes, claves de la organización, auditoría. |
| Analista | Crear y editar casos y grafos, lanzar transforms, importar, exportar, generar informes y machines. |
| Lector | Ver los casos de los que es miembro, sin modificar nada. |
| Auditor | Solo leer la auditoría. |

Dentro de cada caso, además, cada miembro es **propietario, editor o lector**. Quien no es miembro de un caso no lo ve,
ni siquiera sabe que existe. Dar el mínimo rol necesario es la mejor defensa.

## Verificación en dos pasos (MFA)

Cada usuario la activa en **Mi cuenta** con una aplicación de autenticación (pide su contraseña actual). La columna MFA
de **Usuarios** dice quién la tiene. Se recomienda para todas las cuentas, y es imprescindible si Rastro es accesible
desde fuera de una red de confianza. Cambiar la contraseña o activar el MFA cierra las demás sesiones de esa persona.

## Paquetes y claves

En **Administración → Transforms** se activan y desactivan paquetes y transforms, se ajustan caché, tiempo máximo y
cuotas por usuario, y se guardan las claves de la organización (ver [Transforms y fuentes](transforms-y-fuentes.md)).
Al activar un paquete se muestran sus condiciones de uso y tu aceptación queda en la auditoría.

En **Extensiones → Paquetes** se instalan paquetes nuevos subiendo un `.zip` o indicando una URL, mejor con su firma. Un
paquete no ejecuta código en el servidor de Rastro: solo añade tipos de entidad, iconos, machines y servidores
remotos. Sin firma no se puede comprobar quién lo publicó, así que instálalo solo si confías en el origen. Instalar y
desinstalar quedan auditados con el SHA-256 del paquete.

![Paquetes instalados](../capturas/F6/extensiones-paquetes.png)

## Auditoría

En **Auditoría** se consulta todo lo que pasa: inicios de sesión, creación de casos, cambios de rol, ejecuciones de
transforms y machines, búsquedas, exportaciones, instalación de paquetes y acciones de agentes de IA (marcadas como
«Agente»). Se filtra por acción, caso y tipo de actor. Nadie puede editar ni borrar entradas, ni siquiera un
administrador. En F8 se está añadiendo la **exportación** a CSV y JSON Lines para administradores y auditores.

## Retención y purga

Cada caso tiene una fecha **«Conservar hasta»** (`retention_until`). Los datos personales no deben guardarse más allá de
lo necesario, así que al vencer esa fecha se purgan:

| Cuándo | Qué pasa |
|---|---|
| 30 días antes | Aviso al propietario del caso, en la campana. |
| 7 días antes | Segundo aviso. |
| El día que vence | Tercer aviso. |
| 7 días después, sin prórroga | Purga automática. |

- **Prorrogar:** cambia «Conservar hasta» a una fecha posterior antes de la purga. Queda en la auditoría.
- **Qué se purga:** las entidades de categoría *personal* y sus enlaces, las evidencias, las respuestas en bruto, la
  caché del caso y la configuración guardada de sus ejecuciones; en el historial de cambios del grafo se tachan los
  valores de lo purgado.
- **Qué queda:** el resto del grafo. El caso pasa a **archivado** con la marca de purgado y ya no admite cambios, y la
  auditoría registra `case.retention_purged` con los recuentos (nunca los valores).
- **Lo que la purga no alcanza** (límites aceptados; tenlos en cuenta en tu registro de tratamientos):
  - la **auditoría** guarda los recuentos y el **nombre y la descripción del caso**: no pongas datos personales en
    ellos;
  - los **avisos ya enviados** (campana, correo o webhook) no se borran del destino;
  - las **copias de seguridad** conservan los datos hasta que caduquen según tu propia política de copias;
  - la atribución de un dato del panel a un transform se calcula en la web con una regla de **60 segundos** entre el
    alta de la entidad y la ejecución; es orientativa, y la procedencia guardada en el servidor es la que manda.

Antes de la purga, exporta lo que necesites conservar con una base jurídica distinta.

## Copias de seguridad

Guarda copias de la base de datos y del fichero `.env`, sobre todo de `RASTRO_MASTER_KEY`: sin ella no se pueden
descifrar las claves guardadas ni los secretos del MFA. Más detalles de despliegue en el [README](../../README.md).
