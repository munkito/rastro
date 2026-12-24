# Agentes de IA (MCP)

Rastro puede dejar que un asistente de IA consulte tus casos y proponga
acciones, mediante el protocolo MCP. **Está desactivado por defecto** y tú decides qué ve y qué puede hacer.

> **Lo que el agente lee sale de tu equipo hacia el proveedor del modelo que uses.** No abras a un agente casos con
> datos que no deban salir de Rastro.

## Cómo se activa

Hay tres interruptores, todos apagados al empezar:

1. **El servidor** (administrador): variable `RASTRO_MCP_ENABLED=true` en el despliegue. Con `false`, la dirección `/mcp`
   no existe y la web no deja crear tokens.
2. **Un token tuyo:** en **Mi cuenta → Acceso de agentes (MCP)** pulsa **Nuevo token**. Eliges nombre, alcance y
   caducidad (7, 30 o 90 días) y confirmas con tu contraseña (y tu código MFA si lo tienes). El token se muestra **una
   sola vez**: guárdalo. Quien lo tenga puede actuar como tú con ese alcance. Puedes revocarlo cuando quieras.
   - *Solo lectura:* buscar, leer y exportar.
   - *Lectura y escritura:* además añadir entidades, enlaces y notas, y proponer transforms.
3. **El caso:** en cada caso, **«Acceso del agente»** está desactivado. Solo su propietario o un administrador lo
   enciende. Un caso apagado no existe para el agente.

![Tokens de agente](../capturas/F7/agentes-tokens.png)

![Acceso del agente en un caso](../capturas/F7/agentes-acceso-caso.png)

## Qué puede hacer y qué no

El agente tiene **tus mismos permisos**, nunca más: si te quitan de un caso, deja de verlo al instante. Lo que añade al
grafo queda marcado como obra de un agente y se deshace desde la web como cualquier cambio.

## Aprobación humana

Cuando el agente propone ejecutar un transform que trata datos personales, gasta cuota, tiene avisos sin aceptar o es
activo, o cuando propone una machine, **no se ejecuta nada**: aparece una solicitud en **Solicitudes del agente** (y la
campana te avisa). Ahí ves qué transform o machine, sobre qué entidades, con qué ajustes y el motivo que da el agente
(un texto sin verificar). Solo tú puedes **aprobar o rechazar**, desde la web; el agente no tiene forma de hacerlo.
Una solicitud caduca a los 15 minutos si no la resuelves.

![Solicitud pendiente de aprobación](../capturas/F7/agentes-solicitud.png)

## Datos no fiables

Lo que hay en las entidades, notas y respuestas de las fuentes lo puede haber escrito cualquiera. Rastro lo entrega al
agente como datos, no como instrucciones, pero conviene que revises lo que el agente propone antes de aprobarlo.

## Auditoría y límites

Cada llamada del agente queda en la auditoría como «Agente», con el token usado. Hay límites de llamadas por minuto, de
solicitudes pendientes y de tamaño de respuesta.

Para conectar un cliente concreto, mira [mcp/README.md](../../mcp/README.md).
