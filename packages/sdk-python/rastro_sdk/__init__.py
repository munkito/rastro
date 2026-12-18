"""rastro-sdk: cargador y verificador de paquetes, y contrato de los transforms (F2)."""

from rastro_sdk.context import TransformContext
from rastro_sdk.results import InEntity, OutEntity
from rastro_sdk.transform import TransformSpec, TransformSpecError, spec_of, transform

__version__ = "0.1.0"
__all__ = [
    "InEntity",
    "OutEntity",
    "TransformContext",
    "TransformSpec",
    "TransformSpecError",
    "spec_of",
    "transform",
]
