"""Servidor MCP de Rastro (F7, ADR 0014): plugin de interfaz que la API monta en `/mcp` con
`RASTRO_MCP_ENABLED=true`. Importa `rastro_api.core`, nunca `rastro_api.routers`."""

from rastro_mcp.mount import mount

__all__ = ["mount"]
