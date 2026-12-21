"""Ejecuciones de machines: lanzar, consultar, pausar, reanudar, cancelar y responder
(E4; docs/api/F5.md §2).

Reservado por F5 · E3 (F5-PLAN §2.4): ya está montado en `main.py`; su etapa solo añade rutas.
"""

from fastapi import APIRouter

router = APIRouter(tags=["machines"])
