# Transforms y fuentes

Un **transform** consulta una fuente (DNS, RDAP, certificados, reputación, registros mercantiles, sanciones,
filtraciones…) y añade entidades y enlaces al grafo con su procedencia. Cada fuente viene en un **paquete** que un
administrador activa o desactiva. La lista de fuentes y sus condiciones está en [fuentes.md](../fuentes.md).

## Claves de API

Muchas fuentes piden una clave. Hay dos tipos:

- **De la organización:** la pone un administrador en *Administración → Transforms* (hay un **asistente de claves**
  que abre la página del proveedor, comprueba que la clave vale y la guarda). La usan todos los usuarios.
- **Tuya:** en *Mi cuenta → Mis claves de API*. Tiene prioridad sobre la de la organización, y las consultas gastan
  tu propia cuenta en la fuente.

Las claves se guardan cifradas y no se vuelven a mostrar. Si falta una, el transform lo indica en el menú y no se puede
lanzar.

![Diálogo de clave](../capturas/F6b-2/clave-dialogo.png)

## Cuotas y caché

- Cada clave puede tener una **cuota diaria y mensual**. El menú de transforms muestra cuántas te quedan («quedan N
  de M hoy»); al agotarla, la ejecución se rechaza con un mensaje claro.
- Si repites la misma consulta en el mismo caso dentro del tiempo de vida de la caché (24 h por defecto), no se vuelve
  a pedir a la fuente y la salida lo dice. La caché no se comparte entre casos.

![Cuota agotada](../capturas/F6b-1/cuota-agotada.png)

## Activo frente a pasivo

Un transform **pasivo** consulta datos que ya existen en terceros (DNS público, registros, buscadores). Uno **activo**
contacta con el objetivo o deja rastro en él (por ejemplo, pedirle datos directamente). Los activos llevan la marca
«Deja rastro» en el menú y en la administración. Antes de lanzar uno,
valora si puede alertar al objetivo.

## Datos personales

Los transforms que pueden traer datos de personas (titulares de dominios, correos, perfiles, filtraciones…) llevan la
marca «Datos personales». Para lanzarlos:

- el caso debe tener una **base jurídica válida** (si no, se rechazan y queda en la auditoría);
- la primera vez se muestra un aviso que dice qué datos salen y hacia dónde, y debes aceptarlo;
- usa solo lo necesario para la finalidad del caso, y guarda solo las propiedades que necesites.

Los datos personales de un caso se purgan al vencer su plazo de conservación.

## Consultar esta entidad

Los paneles de detalle (Dominio, IP, AS, Correo, Persona y Organización) solo enseñan lo ya guardado; lo que falta
aparece como «sin datos». El botón **Consultar esta entidad** lanza de una vez los transforms de datos que aplican a
esa entidad. Antes te enseña la cuota que gastará y, si alguno es activo, te avisa de que deja rastro en el objetivo.
Cancelar no lanza nada, y cada ejecución queda auditada como cualquier otra.

![Diálogo «Consultar esta entidad»](../capturas/F6c/consultar-entidad-dialogo.png)

## Las condiciones de cada fuente

Cada fuente tiene sus propios términos: algunas solo permiten uso personal o no comercial, otras exigen atribución o
identificarse con un correo de contacto. **Quien activa una fuente y pone su clave acepta esos términos y es
responsable de cumplirlos**, igual que quien despliega Rastro. Al activar un paquete se te muestran sus condiciones y
tu aceptación queda en la auditoría. Rastro no puede comprobar tu uso de cada fuente.

## Servidores remotos

Un paquete puede declarar servidores remotos de transforms. Un administrador los registra en *Extensiones → Servidores
remotos* y puede probar la conexión; sus transforms salen en el menú marcados como «remoto». Rastro solo habla con ellos mediante el protocolo de transforms; los datos que
envíes saldrán hacia ese servidor, así que usa solo los que controles o en los que confíes.

![Probar conexión de un servidor remoto](../capturas/F6/remoto-probar-conexion.png)
