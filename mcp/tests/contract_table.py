"""El contrato de las herramientas tal como lo escribe docs/api/F7-mcp.md §4 (F7 · E7).

Esta tabla se copia **a mano** del documento, no del código: si una herramienta cambia de entrada
o de salida sin que cambie el documento, las pruebas de contrato fallan. Cada herramienta da:

- `write`: «escribe» (alcance `read_write`); `open_world`: llama a fuentes externas;
- `input` / `required`: propiedades de entrada y cuáles son obligatorias;
- `output`: propiedades de primer nivel de `structuredContent`;
- `nested`: propiedades de objetos anidados de la salida (ruta con `[]` para los elementos de
  una lista) o de la entrada (prefijo `in:`);
- `untrusted`: si devuelve datos de terceros (su descripción debe avisar).
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Contract:
    input: frozenset[str]
    required: frozenset[str]
    output: frozenset[str]
    write: bool = False
    open_world: bool = False
    untrusted: bool = False
    nested: dict[str, frozenset[str]] = field(default_factory=dict)


def _s(*names: str) -> frozenset[str]:
    return frozenset(names)


CONTRACT: dict[str, Contract] = {
    # §4.1
    "list_cases": Contract(
        input=_s("status", "cursor", "limit"),
        required=_s(),
        output=_s("cases", "truncated", "next_cursor"),
        nested={
            "cases[]": _s(
                "id", "name", "purpose", "legal_basis", "status", "retention_until", "my_role",
                "graphs",
            ),
            "cases[].graphs[]": _s("id", "name", "version"),
        },
    ),
    # §4.2
    "get_graph_summary": Contract(
        input=_s("graph_id"),
        required=_s("graph_id"),
        output=_s(
            "graph_id", "case_id", "name", "version", "entity_count", "link_count",
            "entities_by_type", "links_by_label_count", "top_entities", "bookmarks", "notes",
            "legal_basis",
        ),
        untrusted=True,
        nested={
            "top_entities[]": _s("id", "type_id", "degree", "untrusted"),
            "top_entities[].untrusted": _s("value"),
            "legal_basis": _s("basis", "valid"),
        },
    ),
    # §4.3
    "search_entities": Contract(
        input=_s("q", "case_id", "graph_id", "type_id", "limit"),
        required=_s("q"),
        output=_s("hits", "truncated"),
        untrusted=True,
        nested={
            "hits[]": _s(
                "case_id", "case_name", "graph_id", "graph_name", "entity_id", "type_id", "score",
                "untrusted",
            ),
            "hits[].untrusted": _s("value"),
        },
    ),
    # §4.4
    "get_entity": Contract(
        input=_s("graph_id", "entity_id", "links_limit", "cursor"),
        required=_s("graph_id", "entity_id"),
        output=_s(
            "id", "type_id", "bookmark", "untrusted", "provenance", "neighbors", "truncated",
            "next_cursor",
        ),
        untrusted=True,
        nested={
            "untrusted": _s("value", "properties", "note"),
            "provenance[]": _s("transform_id", "run_id", "at", "untrusted"),
            "provenance[].untrusted": _s("source", "executed_by"),
            "neighbors[]": _s("link_id", "direction", "entity_id", "type_id", "untrusted"),
            "neighbors[].untrusted": _s("label", "value"),
        },
    ),
    # §4.5
    "list_transforms": Contract(
        input=_s("for_type", "graph_id"),
        required=_s("for_type"),
        output=_s("transforms"),
        nested={
            "transforms[]": _s(
                "id", "display_name", "description", "inputs", "outputs", "settings",
                "personal_data", "active", "needs_api_key", "has_api_key", "quota_used",
                "quota_limit", "needs_approval", "approval_reasons",
            ),
            "transforms[].settings[]": _s("name", "type", "default", "required"),
        },
    ),
    # §4.6
    "run_transform": Contract(
        input=_s("graph_id", "transform_id", "entity_ids", "limit", "settings", "reason"),
        required=_s("graph_id", "transform_id", "entity_ids"),
        output=_s(
            "request_id", "status", "run_id", "approve_url", "expires_at", "reasons", "message"
        ),
        write=True,
        open_world=True,
    ),
    # §4.7
    "run_machine": Contract(
        input=_s("graph_id", "machine_ref", "entity_ids", "reason"),
        required=_s("graph_id", "machine_ref", "entity_ids"),
        output=_s(
            "request_id", "status", "approve_url", "expires_at", "confirm_steps", "disclaimers",
            "message",
        ),
        write=True,
        open_world=True,
        nested={
            "confirm_steps[]": _s("path", "transform_id", "reasons"),
            "disclaimers[]": _s("transform_id", "text"),
        },
    ),
    # §4.8
    "get_agent_request": Contract(
        input=_s("request_id"),
        required=_s("request_id"),
        output=_s(
            "request_id", "kind", "status", "error_code", "expires_at", "decided_at",
            "retry_after_seconds", "run", "machine_run",
        ),
        nested={
            "run": _s("id", "status", "finished", "failed", "new_entities"),
            "machine_run": _s("id", "status", "step_index", "waiting_user"),
        },
    ),
    # §4.9
    "add_entities": Contract(
        input=_s("graph_id", "entities", "op_id"),
        required=_s("graph_id", "entities"),
        output=_s("entities", "version"),
        write=True,
        nested={
            "in:entities[]": _s("type_id", "value", "properties"),
            "entities[]": _s("index", "id", "merged", "merged_existing", "ignored_properties"),
        },
    ),
    # §4.10
    "add_link": Contract(
        input=_s("graph_id", "source_id", "target_id", "label", "op_id"),
        required=_s("graph_id", "source_id", "target_id"),
        output=_s("link_id", "version"),
        write=True,
    ),
    # §4.11
    "annotate": Contract(
        input=_s("graph_id", "entity_id", "note", "bookmark"),
        required=_s("graph_id", "entity_id"),
        output=_s("entity_id", "bookmark", "untrusted", "version"),
        write=True,
        untrusted=True,
        nested={"untrusted": _s("note")},
    ),
    # §4.12 (lee, con rol analyst o admin)
    "export_graph": Contract(
        input=_s("graph_id", "format"),
        required=_s("graph_id", "format"),
        output=_s(
            "graph_id", "format", "filename", "mime_type", "uri", "encoding", "bytes", "sha256",
            "entities", "links",
        ),
        untrusted=True,
    ),
}  # fmt: skip

# entradas con ids: todas son UUID (§2 «los ids son UUID»)
UUID_INPUTS = frozenset(
    {"graph_id", "case_id", "entity_id", "request_id", "source_id", "target_id", "op_id"}
)
# topes numéricos y de longitud de la entrada que fija el documento: (herramienta, ruta) -> valor
BOUNDS: dict[tuple[str, str], dict[str, object]] = {
    ("list_cases", "limit"): {"minimum": 1, "maximum": 100, "default": 50},
    ("list_cases", "status"): {"enum": ["open", "closed", "all"], "default": "open"},
    ("search_entities", "q"): {"minLength": 3, "maxLength": 200},
    ("search_entities", "limit"): {"minimum": 1, "maximum": 50, "default": 20},
    ("get_entity", "links_limit"): {"minimum": 0, "maximum": 100, "default": 50},
    ("run_transform", "entity_ids"): {"minItems": 1, "maxItems": 100},
    ("run_transform", "limit"): {"enum": [12, 50, 256], "default": 12},
    ("run_transform", "settings"): {"maxProperties": 20},
    ("run_transform", "reason"): {"maxLength": 500},
    ("run_machine", "entity_ids"): {"minItems": 1, "maxItems": 100},
    ("run_machine", "reason"): {"maxLength": 500},
    ("add_entities", "entities"): {"minItems": 1, "maxItems": 500},
    ("add_entities", "entities[].value"): {"minLength": 1, "maxLength": 1000},
    ("add_entities", "entities[].properties"): {"maxProperties": 50},
    ("add_link", "label"): {"maxLength": 200},
    ("annotate", "note"): {"minLength": 1, "maxLength": 2000},
}
# enumeraciones de la salida
OUT_ENUMS: dict[tuple[str, str], list[str]] = {
    ("get_entity", "neighbors[].direction"): ["out", "in"],
    ("run_transform", "status"): ["running", "pending_approval"],
    ("run_machine", "status"): ["pending_approval"],
    ("get_agent_request", "kind"): ["transform", "machine"],
    ("export_graph", "encoding"): ["text", "base64"],
}
