# Esquemas del catálogo

- `entity-type.schema.json`: JSON Schema 2020-12 de un tipo de entidad (`plugins/*/entities/*.yaml`).
- `package.schema.json`: JSON Schema del manifiesto `package.yaml`.
- `gen_ts.py`: genera `apps/web/src/lib/catalog.generated.ts` (`EntityTypeId`, `EntityType`).

```bash
uv run python packages/schema/gen_ts.py          # regenerar
uv run python packages/schema/gen_ts.py --check  # CI: falla si no está al día
```

Los YAML de los tipos base viven en el paquete `plugins/core`; aquí no hay tipos. El cargador y el
validador están en `packages/sdk-python/rastro_sdk` (`rastro-sdk verify <paquete>`).
