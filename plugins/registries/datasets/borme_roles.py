"""Vocabulario del BORME (sección A): encabezados de acto, cargos y formas jurídicas.

Los cargos se escriben con las abreviaturas del Registro Mercantil, y su grafía cambia según el
año (`Adm. Unico`, `ADM.UNICO`). Se comparan sin espacios, puntos ni mayúsculas. Un cargo que no
está aquí no se pierde: se conserva tal cual lo escribe el boletín.
"""

import re

# encabezado de un acto que habla de personas → tipo de acto
PERSONNEL_HEADINGS: dict[str, str] = {
    "Nombramientos": "appointment",
    "Ceses/Dimisiones": "cessation",
    "Dimisiones": "resignation",
    "Ceses": "cessation",
    "Reelecciones": "reelection",
    "Revocaciones": "revocation",
    "Cancelaciones de oficio de nombramientos": "appointment_cancellation",
}
CONSTITUTION = "Constitución"
# encabezados de otros actos: solo sirven para cortar el texto en actos; no se interpretan
OTHER_HEADINGS: tuple[str, ...] = (
    "Ampliación de capital",
    "Reducción de capital",
    "Modificaciones estatutarias",
    "Declaración de unipersonalidad",
    "Pérdida del caracter de unipersonalidad",
    "Sociedad unipersonal",
    "Cambio de objeto social",
    "Ampliacion del objeto social",
    "Cambio de denominación social",
    "Cambio de domicilio social",
    "Cambiado el domicilio social",
    "Fusión por absorción",
    "Transformación de sociedad",
    "Escisión parcial",
    "Escisión total",
    "Disolución",
    "Extinción",
    "Reapertura hoja registral",
    "Cierre provisional hoja registral",
    "Auto de declaración de concurso",
    "Auto de conclusión del concurso",
    "Sentencia de calificación del concurso",
    "Desembolso de dividendos pasivos",
    "Emisión de obligaciones",
    "Página web de la sociedad",
    "Situación concursal",
    "Primera sucursal de sociedad extranjera",
    "Fe de erratas",
    "Otros conceptos",
)
ALL_HEADINGS: tuple[str, ...] = tuple(
    sorted(
        [*PERSONNEL_HEADINGS, CONSTITUTION, *OTHER_HEADINGS],
        key=len,
        reverse=True,
    )
)

# etiqueta que nunca es un cargo aunque lleve «: » (campos de los actos generales)
NOT_ROLES = frozenset(
    {
        "domicilio",
        "capital",
        "objeto social",
        "otros conceptos",
        "fe de erratas",
        "duracion",
        "juzgado",
        "juez",
        "resoluciones",
        "firme",
        "fecha de resolucion",
        "socio unico",
        "comienzo de operaciones",
    }
)
REPRESENTAN = "representan"

_ROLE_NAMES: dict[str, str] = {
    "admunico": "Administrador único",
    "admsolid": "Administrador solidario",
    "admsolidar": "Administrador solidario",
    "admmancom": "Administrador mancomunado",
    "administrador": "Administrador",
    "consejero": "Consejero",
    "conind": "Consejero independiente",
    "consjdomini": "Consejero dominical",
    "condelegado": "Consejero delegado",
    "consdelsol": "Consejero delegado solidario",
    "consdelman": "Consejero delegado mancomunado",
    "presidente": "Presidente",
    "vicepresid": "Vicepresidente",
    "vicepresidente": "Vicepresidente",
    "secretario": "Secretario",
    "secrenoconsj": "Secretario no consejero",
    "vsecrnoconsj": "Vicesecretario no consejero",
    "vicesecret": "Vicesecretario",
    "liquidador": "Liquidador",
    "liqunico": "Liquidador único",
    "liqsolid": "Liquidador solidario",
    "liquisoli": "Liquidador solidario",
    "liquidadorm": "Liquidador mancomunado",
    "apoderado": "Apoderado",
    "aposol": "Apoderado solidario",
    "apoderadsol": "Apoderado solidario",
    "apomanc": "Apoderado mancomunado",
    "apoman": "Apoderado mancomunado",
    "apomansoli": "Apoderado mancomunado solidario",
    "auditor": "Auditor",
    "audsupl": "Auditor suplente",
    "audcconsol": "Auditor de cuentas consolidadas",
    "audccon": "Auditor de cuentas consolidadas",
    "socprof": "Socio profesional",
    "repesta": "Representante",
    "repr143rrm": "Representante (art. 143 RRM)",
    "apodsolman": "Apoderado solidario o mancomunado",
    "apodmancomu": "Apoderado mancomunado",
    "admconjunto": "Administrador conjunto",
    "liquidmanc": "Liquidador mancomunado",
    "liqmanc": "Liquidador mancomunado",
    "auditcuent": "Auditor de cuentas",
    "miemcomctr": "Miembro de la comisión de control",
    "secrcomctr": "Secretario de la comisión de control",
    "codemaso": "Consejero delegado mancomunado solidario",
    "consextind": "Consejero externo independiente",
    "consextdom": "Consejero externo dominical",
    "consejecuti": "Consejero ejecutivo",
    "consdominic": "Consejero dominical",
    "vicepresiden": "Vicepresidente",
    "secrnocons": "Secretario no consejero",
}

_KEY_STRIP = re.compile(r"[\s./]+")


def role_key(label: str) -> str:
    return _KEY_STRIP.sub("", label).casefold()


def role_name(label: str) -> str:
    """Nombre completo del cargo, o la etiqueta tal cual si no se conoce."""
    return _ROLE_NAMES.get(role_key(label), label)


def is_known_role(label: str) -> bool:
    return role_key(label) in _ROLE_NAMES


def is_not_role(label: str) -> bool:
    key = " ".join(label.casefold().split())
    return key in NOT_ROLES or key.startswith(("capital", "objeto", "fecha", "domicilio"))


# Forma jurídica al final del nombre (tras quitar un paréntesis final como «(EXTINGUIDA)»).
_LEGAL_TAIL = re.compile(
    r"(?:^|[\s,(])(?:"
    r"S\.?\s?L\.?(?:\s?[UPN]\.?)?|S\.?\s?A\.?(?:\s?[UL]\.?)?|S\.?\s?L\.?\s?P\.?|S\.?\s?C\.?(?:\s?P\.?)?|"
    r"S\.?\s?COOP\.?|S\.?\s?A\.?\s?T\.?|A\.?\s?I\.?\s?E\.?|S\.?\s?R\.?\s?L\.?|S\.?\s?P\.?\s?A\.?|"
    r"SLU|SAU|SLP|SLL|SLNE|SGR|SGIIC|SCR|SICAV|SME|"
    r"GMBH|LTD\.?|LIMITED|INC\.?|LLC|LLP|PLC|B\.?\s?V\.?|N\.?\s?V\.?|A\.?\s?G\.?|S\.?\s?A\.?\s?R\.?\s?L\.?|"
    r"SOCIEDAD(?: LIMITADA| ANONIMA| COOPERATIVA)?(?: PROFESIONAL)?|"
    r"COOPERATIVA|FUNDACION|ASOCIACION|"
    r"AUDITORES|CONSULTORES|ASESORES|ABOGADOS|HOLDING|HOLDINGS|GROUP"
    r")[\s.,)]*$"
)
_TRAILING_PAREN = re.compile(r"\s*\([^()]{1,30}\)\s*$")


def is_legal_entity(name: str) -> bool:
    """Heurística por la forma jurídica al final del nombre (SL, SA, SLP, GMBH, LIMITED…)."""
    text = name.strip().upper()
    for _ in range(2):
        stripped = _TRAILING_PAREN.sub("", text)
        if stripped == text:
            break
        text = stripped
    return len(text) >= 3 and _LEGAL_TAIL.search(text) is not None
