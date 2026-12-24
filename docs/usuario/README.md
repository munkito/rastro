# Guía de usuario de Rastro

Rastro es una plataforma de análisis de vínculos para investigaciones OSINT: dibujas un grafo de entidades (dominios,
IP, correos, personas…), lo amplías consultando fuentes de datos y siempre sabes de dónde salió cada dato.

![Un caso con su grafo](../capturas/F1/02-caso-con-grafo.png)

## Por dónde empezar

| Quiero… | Lee |
|---|---|
| Entrar, crear mi primer caso y lanzar una consulta | [Primeros pasos](primeros-pasos.md) |
| Mover, analizar y buscar en el grafo | [El grafo](grafo.md) |
| Entender claves, cuotas y datos personales | [Transforms y fuentes](transforms-y-fuentes.md) |
| Encadenar consultas que repito | [Machines](machines.md) |
| Traer datos de CSV o XLSX, o sacar imágenes e informes | [Importar y exportar](importar-exportar.md) |
| Gestionar usuarios, paquetes, auditoría y retención | [Administración](administracion.md) |
| Conectar un asistente de IA | [Agentes de IA](agentes-ia.md) |

## Conceptos en una línea

- **Caso:** el expediente. Tiene finalidad, base jurídica, plazo de conservación y miembros. Contiene uno o más grafos.
- **Grafo:** el lienzo con entidades y enlaces.
- **Entidad:** un dato con tipo (dominio, IP, persona…). **Enlace:** la relación entre dos entidades.
- **Transform:** una consulta a una fuente que añade entidades y enlaces nuevos.
- **Procedencia:** el registro de qué transform, de qué fuente y cuándo creó cada dato.
- **Machine:** una receta que encadena transforms.

## Antes de investigar

Rastro sirve para investigar con un fin legítimo y documentado. Lee el [aviso legal y de uso responsable](../AVISO-LEGAL.md):
quien lo usa es responsable de tener una base jurídica para tratar datos personales y de respetar las condiciones de
cada fuente.

## Más documentación

- [Fuentes de datos y sus condiciones](../fuentes.md)
- [Referencia completa de machines](../machines.md)
- [Instalación y arranque](../../README.md)
- [Servidor MCP](../../mcp/README.md)

*Summary (EN): user guide for analysts. Start with "Primeros pasos" (first steps): log in, create a case with
purpose, legal basis and retention date, add entities, run a transform and inspect provenance.*
