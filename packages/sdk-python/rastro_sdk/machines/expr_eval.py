"""Evaluador de las expresiones de las machines, con semántica total y tope de coste.

- Una propiedad que falta vale `null`.
- `==` compara solo valores del mismo tipo (`1` y `1.0` son iguales; los booleanos no son
  números; las listas, elemento a elemento); con tipos distintos es falso. `!=` es su negación,
  así que `properties.x != null` pregunta si la propiedad existe.
- `<`, `<=`, `>`, `>=` solo entre números o entre textos (por punto de código); con `null`,
  booleanos, listas o tipos mezclados son falsos.
- `in` con una lista (pertenencia) o un texto (subcadena); `contains`, `startswith` y
  `endswith` solo con texto; `matches` busca el patrón RE2 compilado al analizar.
- Un término suelto (`properties.open`) solo es verdadero si vale `true`.
- Cada nodo visitado cuesta 1 y cada elemento de lista comparado, otro. Las operaciones de texto
  cuestan además según sus operandos (hallazgo F9 del 21/12/2026): `in`/`contains`, el peor caso
  de la búsqueda de CPython (posiciones x largo de la aguja); `==`, `!=`, `<`…, `startswith` y
  `endswith`, los caracteres comparados; en los dos casos, 1 por cada `CHARS_PER_UNIT`. Pasar de
  2.000 lanza `ExprCostExceeded` (`expr_cost`); también un árbol hecho a mano demasiado hondo.
"""

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from rastro_sdk.machines.expr_lex import ExprCostExceeded
from rastro_sdk.machines.expr_parse import And, Cmp, Expr, ListLit, Lit, Not, Or, Path

MAX_COST = 2_000
# Comparaciones de caracteres por unidad de coste: medido, una unidad de texto tarda lo mismo en
# orden de magnitud que un nodo de una expresión corriente (test_expr_string_cost).
CHARS_PER_UNIT = 1_024
# Un árbol de `parse` no pasa de ~100 niveles (32 de anidamiento por 3 nodos); esto solo
# detiene árboles hechos a mano antes de agotar la pila de Python.
_MAX_NODE_DEPTH = 200

_PRIVATE = tuple(
    ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)
_ORDER = frozenset({"<", "<=", ">", ">="})


@dataclass(frozen=True, slots=True)
class EntityView:
    """Lo que una expresión puede ver de una entidad."""

    type_id: str
    value: str
    properties: Mapping[str, Any] = field(default_factory=dict)
    bookmark: str | None = None


def ip_scope(value: object) -> str | None:
    """`public`, `private`, `loopback`, `link_local`, `reserved` o `multicast`; `None` si
    `value` no es una dirección IP escrita tal cual (sin espacios, ceros a la izquierda ni red)."""
    if not isinstance(value, str):
        return None
    try:
        ip: ipaddress.IPv4Address | ipaddress.IPv6Address = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_loopback:
        return "loopback"
    if ip.is_link_local:
        return "link_local"
    if ip.is_multicast:
        return "multicast"
    if any(ip.version == n.version and ip in n for n in _PRIVATE):
        return "private"
    return "public" if ip.is_global else "reserved"


def evaluate(expr: Expr, view: EntityView, *, budget: int = MAX_COST) -> bool:
    """`True` si `view` cumple `expr`. Solo lanza `ExprCostExceeded`."""
    return _Run(view, budget).visit(expr, 0) is True


def evaluate_counted(expr: Expr, view: EntityView, *, budget: int = MAX_COST) -> tuple[bool, int]:
    """Como `evaluate`, y devuelve también los nodos visitados (para un tope compartido)."""
    run = _Run(view, budget)
    return run.visit(expr, 0) is True, run.cost


class _Run:
    def __init__(self, view: EntityView, budget: int) -> None:
        self.view = view
        self.budget = budget
        self.cost = 0
        self.pos = 0

    def charge(self, n: int) -> None:
        self.cost += n
        if self.cost > self.budget:
            amount = f"{self.budget:,}".replace(",", ".")
            raise ExprCostExceeded("expr_cost", self.pos, f"La evaluación pasa de {amount} nodos")

    def visit(self, node: Expr, depth: int) -> object:
        self.pos = node.pos
        self.charge(1)
        if depth > _MAX_NODE_DEPTH:
            raise ExprCostExceeded("expr_cost", node.pos, "La expresión anida demasiado")
        if isinstance(node, Lit):
            return node.value
        if isinstance(node, Path):
            return self.lookup(node.name)
        if isinstance(node, ListLit):
            return node.items
        if isinstance(node, Not):
            return self.visit(node.operand, depth + 1) is not True
        if isinstance(node, And):
            return all(self.visit(n, depth + 1) is True for n in node.operands)
        if isinstance(node, Or):
            return any(self.visit(n, depth + 1) is True for n in node.operands)
        return self.compare(node, depth + 1)

    def lookup(self, name: str) -> object:
        view = self.view
        if name == "value":
            return view.value
        if name == "entity.type":
            return view.type_id
        if name == "entity.bookmark":
            return view.bookmark
        if name == "entity.ip_scope":
            return ip_scope(view.value)
        if name.startswith("properties."):
            return view.properties.get(name[len("properties.") :])
        return None

    def compare(self, node: Cmp, depth: int) -> bool:
        a = self.visit(node.left, depth)
        b = self.visit(node.right, depth)
        op = node.op
        if isinstance(a, str) and isinstance(b, str):
            self.charge(_text_work(op, a, b) // CHARS_PER_UNIT)
        if op in ("==", "!="):
            if isinstance(a, list | tuple) and isinstance(b, list | tuple) and len(a) == len(b):
                self.charge(len(a))
            return _eq(a, b) is (op == "==")
        if op in _ORDER:
            return _order(op, a, b)
        if op == "in":
            if isinstance(b, str):
                return isinstance(a, str) and a in b
            if isinstance(b, list | tuple):
                self.charge(len(b))
                return any(_scalar_eq(a, x) for x in b)
            return False
        if op == "matches":
            return isinstance(a, str) and node.regex is not None and _search(node.regex, a)
        if not (isinstance(a, str) and isinstance(b, str)):
            return False
        if op == "contains":
            return b in a
        if op == "startswith":
            return a.startswith(b)
        if op == "endswith":
            return a.endswith(b)
        return False


def _find_work(text: str, needle: str) -> int:
    """Peor caso de `needle in text` en CPython: cada posición compara hasta toda la aguja."""
    if len(needle) > len(text):
        return 0
    return (len(text) - len(needle) + 1) * max(1, len(needle))


def _text_work(op: str, a: str, b: str) -> int:
    """Caracteres que compara `op` entre dos textos, en el peor caso."""
    if op == "in":
        return _find_work(b, a)
    if op == "contains":
        return _find_work(a, b)
    if op in ("startswith", "endswith"):
        return min(len(a), len(b))
    if op == "matches":
        return 0  # RE2, lineal y con el texto ya acotado a 8.192 caracteres
    return min(len(a), len(b))  # ==, !=, <, <=, >, >=


def _is_num(x: object) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def _scalar_eq(a: object, b: object) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if _is_num(a) and _is_num(b):
        return a == b
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return False


def _eq(a: object, b: object) -> bool:
    if isinstance(a, list | tuple) and isinstance(b, list | tuple):
        return len(a) == len(b) and all(_scalar_eq(x, y) for x, y in zip(a, b, strict=True))
    return _scalar_eq(a, b)


def _order(op: str, a: Any, b: Any) -> bool:
    if not ((_is_num(a) and _is_num(b)) or (isinstance(a, str) and isinstance(b, str))):
        return False
    if op == "<":
        return bool(a < b)
    if op == "<=":
        return bool(a <= b)
    if op == ">":
        return bool(a > b)
    return bool(a >= b)


def _search(regex: Any, text: str) -> bool:
    """RE2 codifica en UTF-8: un sustituto suelto (\\ud800, posible en JSON) se busca como «?»."""
    try:
        return bool(regex.search(text))
    except UnicodeEncodeError:
        return bool(regex.search(text.encode("utf-8", "replace").decode("utf-8")))
