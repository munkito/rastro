# Primeros pasos

## 1. Entrar

Abre la dirección de tu Rastro e inicia sesión con tu usuario y contraseña. Si tu cuenta tiene verificación en dos
pasos (MFA), te pedirá además el código de 6 dígitos de tu aplicación de autenticación. La primera cuenta la crea quien
instala Rastro; las demás las da de alta un administrador.

![Pantalla de inicio de sesión](../capturas/F1/01-login.png)

Desde **Mi cuenta** puedes cambiar la contraseña (mínimo 12 caracteres), activar el MFA y guardar tus propias claves
de API. El idioma (español o inglés) y el tema claro u oscuro se cambian en la barra superior.

## 2. Crear un caso

En **Casos** pulsa **Nuevo caso**. Rellena:

| Campo | Qué poner |
|---|---|
| Nombre | Cómo reconocerás el caso. |
| Finalidad | Para qué investigas (entre 10 y 2000 caracteres). Es obligatoria. |
| Base jurídica | Consentimiento, obligación legal, interés público, interés legítimo o seguridad interna. Es obligatoria. |
| Ponderación | Solo con interés legítimo: por qué tu interés prevalece sobre los derechos de las personas afectadas (mínimo 50 caracteres). |
| Conservar hasta | Hasta cuándo se guardará el caso. Debe ser una fecha futura. Al vencer, los datos personales se purgan (ver [Administración](administracion.md)). |
| Fecha de revisión | Cuándo volver a comprobar que el caso sigue justificado. |
| Etiquetas | Opcionales, separadas por comas. |

La finalidad y la base jurídica no son trámite: los transforms que tratan datos personales, las importaciones, los
informes y las machines se niegan a funcionar en un caso sin base jurídica válida (abierto y con la revisión al día).

Dentro del caso puedes crear varios **grafos** y añadir **miembros** con un rol: propietario, editor o lector.

## 3. Añadir entidades

Abre un grafo. Hay tres formas de añadir entidades:

- **Paleta:** arrastra un tipo (Dominio, IP, Correo…) al lienzo. Entra con un valor de ejemplo; haz doble clic para
  editarlo.
- **Pegar:** pulsa **Pegar entidades** y pega una lista (una por línea o separadas por espacios o comas). Rastro
  detecta el tipo de cada una y te enseña una vista previa antes de crearlas.
- **Importar** desde un fichero (ver [Importar y exportar](importar-exportar.md)).

Para enlazar dos entidades, selecciónalas y pulsa **Enlazar**. Todo se puede deshacer y rehacer (Ctrl+Z deshace); pulsa
**?** para ver todos los atajos.

![Un dominio recién creado en el grafo](../capturas/F1/04-dominio-creado.png)

## 4. Lanzar un transform

1. Haz clic derecho sobre una o varias entidades. El menú muestra los transforms que se pueden aplicar a ese tipo,
   agrupados por set.
2. Elige el **límite de resultados** y pulsa el transform (o **Ejecutar los N de este set**).
3. Si la fuente tiene condiciones de uso, se te enseñan la primera vez y las aceptas; queda en la auditoría.
4. Los resultados llegan al grafo según se obtienen. El panel **Salida de transforms** muestra el avance y los errores,
   y puedes cancelar la ejecución.

![Menú de transforms](../capturas/F2/01-menu-transforms.png)

Un ejemplo típico: Dominio → direcciones IP (DNS) → sistema autónomo (RIPEstat). Cada paso crea entidades nuevas
sobre las que puedes seguir.

## 5. Ver la procedencia

Selecciona una entidad o un enlace y abre el panel **Detalle**. En **Procedencia** verás, por cada vez que un transform
aportó el dato: la fuente, el transform y su versión, la fecha, quién lo lanzó y la huella (SHA-256) de la respuesta
guardada. Una entidad creada a mano dice «Sin procedencia: esta entidad se creó a mano».

![Procedencia de un sistema autónomo](../capturas/F2/03-procedencia-del-as.png)

Para los tipos Dominio, IP, AS, Correo, Persona y Organización, el panel de detalle además resume lo que ya se sabe,
siempre con datos ya guardados: abrirlo no consulta ninguna fuente.

## Siguiente paso

[El grafo](grafo.md) · [Transforms y fuentes](transforms-y-fuentes.md)
