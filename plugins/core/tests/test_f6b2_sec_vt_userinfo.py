"""Escaneo de F6b-2 (F1): el usuario y la contraseña de una URL nunca llegan a VirusTotal."""

import base64

import pytest
import respx
from test_transforms_vt_abuse import VT, go, vt_obj


@pytest.mark.parametrize(
    "url,sent",
    [
        ("https://admin:S3cret@intranet.example/x?y=1", "https://intranet.example/x?y=1"),
        ("http://user@example.com/", "http://example.com/"),
    ],
)
@respx.mock
async def test_url_lookup_drops_userinfo(url: str, sent: str) -> None:
    uid = base64.urlsafe_b64encode(sent.encode()).decode().rstrip("=")
    route = respx.get(f"{VT}/urls/{uid}").respond(200, json=vt_obj(reputation=0))
    out, _ = await go("core.virustotal.url", "rastro.URL", url)
    assert route.called, "la consulta debe ir sin usuario ni contraseña"
    for call in respx.calls:
        assert "S3cret" not in str(call.request.url) and "admin" not in str(call.request.url)
        assert base64.urlsafe_b64encode(b"admin:S3cret").decode()[:8] not in str(call.request.url)
    assert out and out[0].value == url  # la entidad no cambia
