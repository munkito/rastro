"""F3: los errores de la fuente no llevan credenciales, ruta ni consulta del resolvedor admin."""

import httpx
import pytest
import respx
from infra_tests_helpers import run

SECRET = "https://usr:pa55w0rd@dns.example:8443/perfil-privado/abc?key=tok3n"
LEAKS = ("usr", "pa55w0rd", "perfil-privado", "tok3n", "key=")


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(200, content=b"<html>no json</html>")],
)
@respx.mock
async def test_error_del_resolvedor_solo_nombra_el_origen(response: httpx.Response) -> None:
    respx.get(url__regex=r"https://dns\.example:8443/.*").mock(return_value=response)
    with pytest.raises(Exception, match=r"dns\.example:8443") as err:
        await run("infra.typosquat.domain", "rastro.Domain", "ejemplo.com", resolver=SECRET)
    text = str(err.value)
    assert not any(leak in text for leak in LEAKS), text
