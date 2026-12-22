"""F2: los errores de la fuente no llevan credenciales, ruta ni consulta del resolvedor admin."""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx
import pytest
import respx

if TYPE_CHECKING:
    from core_tests_helpers import Run

SECRET = "https://usr:pa55w0rd@dns.example:8443/perfil-privado/abc?key=tok3n"
LEAKS = ("usr", "pa55w0rd", "perfil-privado", "tok3n", "key=")


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, content=b"<html>no json</html>")],
)
@respx.mock
async def test_error_del_resolvedor_solo_nombra_el_origen(
    run: Run, response: httpx.Response
) -> None:
    respx.get(url__regex=r"https://dns\.example:8443/.*").mock(return_value=response)
    with pytest.raises(Exception, match=r"dns\.example:8443") as err:
        await run("core.dns.domain_to_ipv4", "rastro.Domain", "ejemplo.com", resolver=SECRET)
    text = str(err.value)
    assert not any(leak in text for leak in LEAKS), text
