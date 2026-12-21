"""Avisos en la aplicación del usuario (E6; docs/api/F5.md §6.1).

Reservado por F5 · E3 (F5-PLAN §2.4): ya está montado en `main.py`; su etapa solo añade rutas.
"""

from fastapi import APIRouter

router = APIRouter(tags=["notifications"])
