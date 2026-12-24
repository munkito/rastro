# Política de seguridad

*English below.*

## Cómo avisar de una vulnerabilidad

Usa el **aviso privado de vulnerabilidades de GitHub**: pestaña *Security* del repositorio → *Report a vulnerability*.
Así el aviso solo lo ven los mantenedores hasta que haya una corrección.

**No abras una issue pública** ni publiques detalles antes de que se corrija.

Incluye, si puedes:

- la versión o el commit afectado;
- qué parte falla (API, worker, interfaz, un paquete de fuentes, el servidor MCP…);
- los pasos para reproducirlo y el impacto que ves;
- si ya se está explotando.

## Qué esperar

- Acuse de recibo en unos días. Es un proyecto mantenido por voluntarios: no hay plazos garantizados.
- Te diremos si lo confirmamos, cómo lo vamos a corregir y cuándo se publicará el aviso.
- Si quieres, te citamos en el aviso.

## Versiones con soporte

Solo la última versión de la rama `main`.

## Dentro del alcance

Autenticación y sesiones, permisos entre casos y roles, cifrado de claves, peticiones salientes (SSRF), importación de
ficheros, inyección en la interfaz (XSS), el servidor MCP y los paquetes instalables.

## Fuera del alcance

- Vulnerabilidades de un despliegue concreto mal configurado (por ejemplo, expuesto en Internet sin cortafuegos ni MFA).
- Ataques que exigen ser ya administrador.
- Fallos de las fuentes de datos de terceros.
- Informes automáticos sin una prueba de que se pueden explotar.

---

## Reporting a vulnerability (English)

Please use **GitHub private vulnerability reporting**: the repository's *Security* tab → *Report a vulnerability*.
Do not open a public issue or disclose details before a fix is available. Include the affected version or commit, the
component, reproduction steps and the impact. This is a volunteer-maintained project, so there are no guaranteed
response times. Only the latest `main` is supported.
