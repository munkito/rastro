"""Analizador puro de un anuncio del BORME (sección A, actos inscritos).

El texto de cada anuncio es semiestructurado: un párrafo con actos que empiezan por un encabezado
(`Nombramientos. Adm. Unico: X;Y. Representan: Z. Ceses/Dimisiones. …`) y acaban en los datos
registrales. Esta función no abre red ni ficheros y no lanza excepciones por texto raro: lo que
no entiende lo guarda como acto `other` con su texto (≤ 1.000 caracteres), nunca lo inventa.
El resultado no es oficial: solo lo es el PDF del BOE.
"""

import re
from dataclasses import dataclass, field
from typing import Any

from .borme_roles import (
    ALL_HEADINGS,
    CONSTITUTION,
    PERSONNEL_HEADINGS,
    REPRESENTAN,
    is_known_role,
    is_legal_entity,
    is_not_role,
    role_name,
)

MAX_TEXT = 256 * 1024  # caracteres del anuncio que se analizan (el resto se descarta)
MAX_OTHER_TEXT = 1000
MAX_APPOINTMENTS_PER_ACT = 200
MAX_NAME = 200
MAX_COMPANY = 512
MAX_DOMICILE = 300

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACES = re.compile(r"\s+")
_TITLE = re.compile(r"^\s*(\d{1,9})\s+-\s+(.+)$", re.S)
_ABBREV_END = re.compile(r"\b[A-Z]\.[A-Z]$")
_ABBREV_DOT = re.compile(r"\b[A-Z]\.[A-Z]\.$")
_HEADING = re.compile(
    r"(?:^|(?<=\. ))(" + "|".join(re.escape(h) for h in ALL_HEADINGS) + r")(?=\.(?:\s|$)|:|\s*$)"
)
_LABEL = re.compile(
    r"[A-Za-zÁÉÍÓÚÑÜáéíóúñü][A-Za-zÁÉÍÓÚÑÜáéíóúñü0-9./]{0,24}"
    r"(?: [A-Za-zÁÉÍÓÚÑÜáéíóúñü0-9./]{1,12}){0,2}(?=: )"
)
# fin de la lista de nombres: un punto y a continuación otra frase (Mayúscula+minúscula, o un
# cargo en mayúsculas con «:»), o el final del texto. «J. S. F. OIL» no corta: «S.» no es frase
_BOUNDARY = re.compile(r"\.(?:\s+(?=[A-ZÁÉÍÓÚÑ][a-záéíóúñ]|[A-Z][A-Z.]{1,19}: )|\s*$)")
_REGISTRY = re.compile(r"\s*Datos registrales\.(.*)$", re.S)
_SHEET = re.compile(r"\bH\s+([A-Z]{1,2}\s*\d{1,9})\b")
_INSCRIPTION = re.compile(r"\bI/A\s+(\d{1,5})\b")
_REG_DATE = re.compile(r"\(\s*(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})\s*\)")
_START = re.compile(r"Comienzo de operaciones:\s*(\d{1,2})\.(\d{1,2})\.(\d{2}|\d{4})")
_CAPITAL = re.compile(
    r"Capital(?: suscrito)?:\s*(\d{1,3}(?:\.\d{3})*(?:,\d{1,2})?|\d+(?:,\d{1,2})?) Euros"
)
_DOMICILE = re.compile(rf"Domicilio:\s*(.{{1,{MAX_DOMICILE}}}?)(?:\.? Capital\b|$)", re.S)


@dataclass(frozen=True)
class Appointment:
    role: str  # nombre completo del cargo, o la etiqueta del boletín si no se conoce
    role_code: str  # etiqueta tal cual la escribe el boletín
    name: str
    kind: str  # person | organization
    represented_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "role": self.role,
            "code": self.role_code,
            "name": self.name,
            "kind": self.kind,
        }
        if self.represented_by:
            out["represented_by"] = self.represented_by
        return out


@dataclass(frozen=True)
class Act:
    type: str  # constitution, appointment, cessation, resignation, reelection, revocation,
    # appointment_cancellation u other
    label: str  # encabezado tal cual («Nombramientos»), vacío si el texto no lo trae
    appointments: tuple[Appointment, ...] = ()
    text: str = ""  # solo en `other`, ≤ 1.000 caracteres
    fields: dict[str, str] = field(default_factory=dict)  # solo en `constitution`

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"type": self.type, "label": self.label}
        if self.appointments:
            out["appointments"] = [a.to_dict() for a in self.appointments]
        if self.text:
            out["text"] = self.text
        if self.fields:
            out["fields"] = dict(self.fields)
        return out


@dataclass(frozen=True)
class Announcement:
    number: int
    company: str
    acts: tuple[Act, ...]
    registry: dict[str, str] = field(default_factory=dict)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "number": self.number,
            "company": self.company,
            "acts": [a.to_dict() for a in self.acts],
        }
        if self.registry:
            out["registry"] = dict(self.registry)
        if self.truncated:
            out["truncated"] = True
        return out


_DOTTED = re.compile(r"(?<![\w.])(?:[^\W\d_]\.){2,}")


def squash_dots(text: str) -> str:
    """«ACME S.L.» → «ACME SL»: quita los puntos de las siglas (S.L., S.A.U.). Sirve para que el
    nombre se encuentre igual escrito con y sin puntos."""
    return _DOTTED.sub(lambda m: m.group(0).replace(".", ""), text)


def _clean(text: str) -> str:
    return _SPACES.sub(" ", _CONTROL.sub(" ", text)).strip()


def _iso(day: str, month: str, year: str) -> str | None:
    y = int(year)
    if len(year) == 2:
        y += 2000 if y <= 30 else 1900
    try:
        d, m = int(day), int(month)
        if not (1 <= m <= 12 and 1 <= d <= 31 and 1900 <= y <= 2100):
            return None
        import calendar

        if d > calendar.monthrange(y, m)[1]:
            return None
    except ValueError:
        return None
    return f"{y:04d}-{m:02d}-{d:02d}"


def parse_title(text: str) -> tuple[int, str] | None:
    """`«279265 - ACME SL.»` → `(279265, "ACME SL")`. None si no tiene esa forma."""
    m = _TITLE.match(text or "")
    if not m:
        return None
    company = _clean(m.group(2))
    if company.endswith(".") and not _ABBREV_DOT.search(company):
        company = company[:-1].rstrip()
    company = company[:MAX_COMPANY].strip()
    return (int(m.group(1)), company) if company else None


def _registry(tail: str) -> dict[str, str]:
    out: dict[str, str] = {}
    if m := _SHEET.search(tail):
        out["sheet"] = _SPACES.sub(" ", m.group(1))
    if m := _INSCRIPTION.search(tail):
        out["inscription"] = m.group(1)
    m = _REG_DATE.search(tail)
    if m and (iso := _iso(*m.groups())) is not None:
        out["date"] = iso
    return out


def _names(run: str) -> list[str]:
    out = []
    for raw in run.split(";"):
        name = _clean(raw)
        if name.endswith(".") and not _ABBREV_DOT.search(name):
            name = name[:-1].rstrip()
        if any(c.isalpha() for c in name) and 2 <= len(name) <= MAX_NAME:
            out.append(name)
    return out


def _is_upper(name: str) -> bool:
    return name == name.upper()


def _roles(content: str) -> tuple[list[Appointment], str]:
    """Pares `Cargo: nombres` al principio del texto del acto y lo que sobra."""
    items: list[Appointment] = []
    pos = 0
    while pos < len(content):
        m = _LABEL.match(content, pos)
        if not m:
            break
        label = m.group(0)
        start = m.end() + 2
        b = _BOUNDARY.search(content, start)
        run_end, nxt = (b.start(), b.end()) if b else (len(content), len(content))
        run = content[start:run_end]
        if b and _ABBREV_END.search(run):  # «S.L.» cuyo último punto cerró la frase
            run += "."
        if _clean(label).casefold() == REPRESENTAN:
            if not items:  # «Representan» sin sociedad a la que representar: no se inventa
                pos = nxt
                continue
            reps = _names(run)
            last = items[-1]
            items[-1] = Appointment(
                last.role, last.role_code, last.name, "organization", "; ".join(reps) or None
            )
            pos = nxt
            continue
        names = _names(run)
        if is_not_role(label) or (
            not is_known_role(label) and not (names and all(map(_is_upper, names)))
        ):
            break
        for name in names:
            if len(items) >= MAX_APPOINTMENTS_PER_ACT:
                break
            kind = "organization" if is_legal_entity(name) else "person"
            items.append(Appointment(role_name(label), label, name, kind))
        pos = nxt
    return items, content[pos:].strip()


def _constitution(content: str) -> dict[str, str]:
    out: dict[str, str] = {}
    m = _START.search(content)
    if m and (iso := _iso(*m.groups())) is not None:
        out["start_date"] = iso
    if m := _CAPITAL.search(content):
        out["capital"] = f"{m.group(1)} EUR"
    m = _DOMICILE.search(content)
    if m and (domicile := _clean(m.group(1)).rstrip(".")):
        out["domicile"] = domicile
    return out


def _other(label: str, text: str) -> Act | None:
    text = _clean(text)[:MAX_OTHER_TEXT]
    return Act("other", label, text=text) if text or label else None


def _acts(body: str) -> list[Act]:
    marks = list(_HEADING.finditer(body))
    acts: list[Act] = []
    lead = body[: marks[0].start()] if marks else body
    if act := _other("", lead) if _clean(lead) else None:
        acts.append(act)
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        heading = m.group(1)
        content = body[m.end() : end].lstrip(".: ")
        if heading in PERSONNEL_HEADINGS:
            appointments, rest = _roles(content)
            if appointments:
                acts.append(Act(PERSONNEL_HEADINGS[heading], heading, tuple(appointments)))
            if rest and (act := _other("" if appointments else heading, rest)):
                acts.append(act)
        elif heading == CONSTITUTION:
            acts.append(Act("constitution", heading, fields=_constitution(content)))
        elif act := _other(heading, content):
            acts.append(act)
    return acts


def parse_announcement(title: str, body: str) -> Announcement | None:
    """Anuncio completo a partir de su título y su párrafo. None si el título no es válido o no
    hay ningún acto."""
    head = parse_title(title)
    if head is None:
        return None
    text = body or ""
    truncated = len(text) > MAX_TEXT
    text = text[:MAX_TEXT]
    registry: dict[str, str] = {}
    if m := _REGISTRY.search(text):
        registry = _registry(m.group(1))
        text = text[: m.start()]
    acts = _acts(_clean(text))
    if not acts:
        return None
    return Announcement(head[0], head[1], tuple(acts), registry, truncated)
