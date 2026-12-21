"""Solicitudes del agente que aprueba una persona (F7; docs/api/F7.md §2). Reservado por E1 y
montado en `main.py`; las rutas las añade E3."""

from fastapi import APIRouter

router = APIRouter(prefix="/api/agent-requests", tags=["agents"])
