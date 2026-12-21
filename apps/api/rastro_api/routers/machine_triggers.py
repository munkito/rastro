"""Activación de los triggers de una machine en un grafo (E5; docs/api/F5.md §4).

Reservado por F5 · E3 (F5-PLAN §2.4): ya está montado en `main.py`; su etapa solo añade rutas.
"""

from fastapi import APIRouter

router = APIRouter(tags=["machines"])
