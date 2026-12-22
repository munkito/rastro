# Paquete `sanctions`

Listas de sanciones oficiales (F6b-1, plan interno de F6b-1, D1 y E5). Las listas se descargan cada 24 h
como conjuntos de datos y los transforms las consultan en local, sin red.

| Transform | Entrada → salida | Datos personales | Conjuntos |
|---|---|---|---|
| `sanctions.lists.person` | Person → `rastro.SanctionsEntry` (solo individuos) | sí | los cuatro |
| `sanctions.lists.organization` | Organization, Company → `rastro.SanctionsEntry` (solo entidades) | no | los cuatro |

| Conjunto | Fuente | Analizador | Tope |
|---|---|---|---|
| `sanctions.eu_fsf` | Lista consolidada de la UE (XML FSF, ~33 MB, token público en la URL) | `datasets/eu_fsf.py` | 64 MiB |
| `sanctions.ofac_sdn` | OFAC `SDN.XML` (302 a una URL firmada) | `datasets/ofac.py` | 64 MiB |
| `sanctions.ofac_cons` | OFAC `CONSOLIDATED.XML` | `datasets/ofac.py` | 16 MiB |
| `sanctions.un_sc` | Consejo de Seguridad de la ONU `consolidated.xml` | `datasets/un_sc.py` | 16 MiB |

Notas:

- Cada resultado es «LISTA · nombre» con `list`, `list_key`, `program`, `listed_at` (si la lista lo da; OFAC no),
  `aliases` (≤ 20) y `score` (0–100), y el enlace dice «posible coincidencia (N)». Nunca se afirma identidad ni se
  funde con la persona u organización investigada (tipo y valor propios).
- Setting `min_score` (85 por defecto; entero de 60 a 100, si no, error). Puntuación: trigramas sobre nombre y alias
  normalizados (acentos, mayúsculas y orden de palabras no cuentan; otros alfabetos se conservan).
- Si una lista no está descargada, está apagada o falló al actualizarse, el transform avisa (con la fecha de sus datos)
  y sigue con las demás; si ninguna se puede leer, falla.
- La UE exige un token público no documentado que puede cambiar: si deja de valer (403), el conjunto queda en error en
  la administración y se siguen usando los datos anteriores. El token está en la URL de `package.yaml`.
- Los analizadores leen con `iterparse` (memoria constante), saltan barcos y aeronaves y rechazan XML con DTD o con otra
  estructura (error: el núcleo deja la generación anterior).
- Pruebas: `plugins/sanctions/tests` (ficheros de ejemplo con nombres inventados y estructura real, en `fixtures/`) y
  `apps/api/tests/test_sanctions_*.py` (con Postgres). Copia de los ficheros para el E2E:
  `scripts/e2e/stub_data/sanctions_lists.json`.
