"""CSV de entidades y enlaces: exporta un ZIP con entities.csv y links.csv e importa ese par."""

import csv
import io
import json
import zipfile
from typing import Any

from rastro_sdk.formats import (
    ExportGraph,
    ImportSource,
    ParsedEntity,
    ParsedGraph,
    ParsedLink,
    Skipped,
    exporter,
    importer,
)
from rastro_sdk.safe_io import FormatError, neutralize, open_zip, read_csv

from ._common import json_container, put, to_float, to_int

ENTITY_COLS = ["id", "type", "value", "x", "y", "note", "weight", "bookmark"]
LINK_COLS = ["id", "source", "target", "label", "direction", "style", "thickness", "color", "count"]
SAFE_NEXT = "=+-@\t\r'"  # lo que `neutralize` protege con un apóstrofo delante


# --- Exportar --------------------------------------------------------------------------------


def _str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def _table(header: list[str], keys: list[str], items: list[dict[str, Any]], pick: Any) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header + [f"p:{k}" for k in keys])
    for it in items:
        cells = [*pick(it), *((it.get("properties") or {}).get(k) for k in keys)]
        w.writerow([neutralize(_str(c)) for c in cells])
    return buf.getvalue().encode("utf-8-sig")


def _prop_names(items: list[dict[str, Any]]) -> list[str]:
    return sorted({str(k) for it in items for k in (it.get("properties") or {})})


@exporter(
    id="core.csv",
    display_name="CSV (ZIP con entidades y enlaces)",
    extension=".csv.zip",
    media_type="application/zip",
)
def write(graph: ExportGraph) -> bytes:
    ents = [dict(e) for e in graph.entities]
    links = [dict(ln) for ln in graph.links]
    ent_csv = _table(
        ENTITY_COLS,
        _prop_names(ents),
        ents,
        lambda e: [
            e["id"],
            e["type_id"],
            e["value"],
            e.get("x"),
            e.get("y"),
            e.get("note"),
            e.get("weight"),
            e.get("bookmark"),
        ],
    )
    link_csv = _table(
        LINK_COLS,
        _prop_names(links),
        links,
        lambda ln: [
            ln["id"],
            ln["source_id"],
            ln["target_id"],
            ln.get("label"),
            ln.get("direction"),
            ln.get("style"),
            ln.get("thickness"),
            ln.get("color"),
            ln.get("count"),
        ],
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        put(zf, "entities.csv", ent_csv)
        put(zf, "links.csv", link_csv)
    return buf.getvalue()


# --- Importar --------------------------------------------------------------------------------


def _undo(cell: str) -> str:
    if len(cell) > 1 and cell[0] == "'" and cell[1] in SAFE_NEXT:
        return cell[1:]
    return cell


class _Sheet:
    def __init__(self, name: str, data: bytes) -> None:
        rows = read_csv(data).rows
        if not rows:
            raise FormatError("bad_header", f"{name} está vacío")
        self.name = name
        self.head = rows[0]
        self.rows = rows[1:]

    def need(self, *cols: str) -> None:
        missing = [c for c in cols if c not in self.head]
        if missing:
            raise FormatError("bad_header", f"{self.name}: faltan las columnas {missing}")

    def records(self) -> list[tuple[int, dict[str, str]]]:
        out = []
        for n, row in enumerate(self.rows, 2):
            if not any(c.strip() for c in row):
                continue
            out.append(
                (n, {h: _undo(row[i]) if i < len(row) else "" for i, h in enumerate(self.head)})
            )
        return out


def _props(rec: dict[str, str]) -> dict[str, Any]:
    return {k[2:]: json_container(v) for k, v in rec.items() if k.startswith("p:") and v != ""}


@importer(id="core.csv_pair", display_name="CSV (ZIP con entidades y enlaces)", extensions=[".zip"])
def parse(src: ImportSource) -> ParsedGraph:
    z = open_zip(src.data)
    names = z.names()
    if "entities.csv" not in names:
        raise FormatError("csv_pair_missing", "El ZIP no trae entities.csv")
    ents = _Sheet("entities.csv", z.read("entities.csv"))
    ents.need("type", "value")
    out = ParsedGraph()
    refs: set[str] = set()
    for n, rec in ents.records():
        try:
            ref = rec.get("id") or f"r{n}"
            if ref in refs:
                raise ValueError(f"id repetido {ref!r}")
            if not rec["type"] or not rec["value"]:
                raise ValueError("faltan el tipo o el valor")
            out.entities.append(
                ParsedEntity(
                    ref=ref,
                    type_id=rec["type"],
                    value=rec["value"],
                    properties=_props(rec),
                    x=to_float(rec.get("x")),
                    y=to_float(rec.get("y")),
                    note=rec.get("note", ""),
                    weight=to_int(rec.get("weight")),
                    bookmark=rec.get("bookmark") or None,
                    row=n,
                )
            )
            refs.add(ref)
        except ValueError as exc:
            out.skipped.append(Skipped(n, f"entities.csv fila {n}: {exc}"))
    if "links.csv" in names:
        _links(_Sheet("links.csv", z.read("links.csv")), refs, out)
    return out


def _links(sheet: _Sheet, refs: set[str], out: ParsedGraph) -> None:
    sheet.need("source", "target")
    for n, rec in sheet.records():
        try:
            if rec["source"] not in refs or rec["target"] not in refs:
                raise ValueError("extremo inexistente")
            out.links.append(
                ParsedLink(
                    source=rec["source"],
                    target=rec["target"],
                    label=rec.get("label", ""),
                    direction=rec.get("direction") or "forward",
                    style=rec.get("style") or "solid",
                    thickness=to_int(rec.get("thickness"), 1),
                    color=rec.get("color") or None,
                    properties=_props(rec),
                    count=max(to_int(rec.get("count"), 1), 1),
                )
            )
        except ValueError as exc:
            out.skipped.append(Skipped(n, f"links.csv fila {n}: {exc}"))
