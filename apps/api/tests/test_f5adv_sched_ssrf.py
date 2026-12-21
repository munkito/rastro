"""Adversariales F5 · E6: SSRF y validación de la URL de los webhooks (F5-21; F5.md §6.2). Caja negra.

Un receptor real en 127.0.0.1 comprueba que nada llega a él por vías que deberían estar bloqueadas."""
# ruff: noqa: E501, S104

import pytest

from rastro_api.core.machines import webhooks
from rastro_api.settings import get_settings
from rastro_worker.webhook_job import deliver_webhook
from tests.conftest import Client, MakeClient
from tests.f5adv_sched_support import Raw, job_ctx, mk_hook
from tests.schedule_fixtures import Receiver

BASE = "/api/admin/webhooks"


@pytest.fixture(autouse=True)
def _sin_permitidos(monkeypatch: pytest.MonkeyPatch) -> None:
    """El entorno de pruebas permite 127.0.0.1 al worker: aquí la API no permite nada."""
    monkeypatch.setattr(get_settings(), "egress_allow_raw", "")


LOOPBACK = [
    "http://127.0.0.1:{p}/h", "http://localhost:{p}/h", "http://LOCALHOST:{p}/h",
    "http://localhost.:{p}/h", "http://[::1]:{p}/h", "http://0.0.0.0:{p}/h",
    "http://[::]:{p}/h", "http://2130706433:{p}/h", "http://0x7f000001:{p}/h",
    "http://0177.0.0.1:{p}/h", "http://0x7f.0.0.1:{p}/h", "http://127.1:{p}/h",
    "http://127.0.1:{p}/h", "http://[::ffff:127.0.0.1]:{p}/h", "http://[::ffff:7f00:1]:{p}/h",
    "http://127.0.0.1.:{p}/h", "http://0:{p}/h", "http://017700000001:{p}/h",
    "http://127.000.000.001:{p}/h", "http://127.255.255.254:{p}/h",
    "http://good.example\\@127.0.0.1:{p}/h", "http://127.0.0.1:{p}\\@good.example/h",
    "http://127.0.0.1:{p}#@good.example/h", "http://127.0.0.1:{p}?@good.example/h",
]  # fmt: skip
PRIVATE = [
    "http://10.0.0.1/", "http://10.255.255.255/", "http://172.16.0.1/", "http://172.31.255.254/",
    "http://192.168.0.1/", "http://192.168.255.1/", "http://169.254.169.254/latest/meta-data/",
    "http://169.254.0.1/", "https://169.254.169.254/", "http://169.254.169.254:80/",
    "http://169.254.169.254./", "http://[fd00::1]/", "http://[fe80::1]/",
    "http://[fc00::1]/", "http://[::ffff:169.254.169.254]/", "http://[::ffff:10.0.0.1]/",
    "http://[::ffff:a9fe:a9fe]/", "http://2852039166/", "http://0xa9fea9fe/",
    "http://0251.0376.0251.0376/", "http://169.254.43/", "http://[fd00:ec2::254]/",
]  # fmt: skip
CANONICAL = ["169.254.169.254", "10.0.0.5", "172.16.5.5", "192.168.1.1", "127.0.0.1", "0.0.0.0"]


async def _try(admin: Client, url: str) -> tuple[int, dict[str, object] | None]:
    r = await admin.post(BASE, json={"name": "x", "url": url})
    if r.status_code == 422:
        return 422, None
    assert r.status_code == 201, (url, r.text)
    t = await admin.post(f"{BASE}/{r.json()['id']}/test")
    assert t.status_code == 200, (url, t.text)
    await admin.delete(f"{BASE}/{r.json()['id']}")
    body: dict[str, object] = t.json()
    return 201, body


@pytest.mark.parametrize("tpl", LOOPBACK)
async def test_variantes_de_loopback_no_llegan(admin: Client, tpl: str) -> None:
    async with Receiver() as rx:
        code, res = await _try(admin, tpl.format(p=rx.port))
        assert rx.requests == [], tpl
    if code == 201:
        assert res is not None and res["ok"] is False and res["status"] is None, tpl


@pytest.mark.parametrize("tpl", LOOPBACK[:8] + LOOPBACK[-4:])
async def test_variantes_de_loopback_en_el_job_no_llegan(admin: Client, tpl: str) -> None:
    async with Receiver() as rx:
        try:
            w = await mk_hook(admin, tpl.format(p=rx.port))
        except AssertionError:
            return  # rechazada al crear: vale
        out = await deliver_webhook(job_ctx(()), "d", w["id"], "test", "{}")
        assert rx.requests == [] and out != "ok"


@pytest.mark.parametrize("url", PRIVATE)
async def test_redes_privadas_y_metadatos_se_bloquean(admin: Client, url: str) -> None:
    code, res = await _try(admin, url)
    if code == 201:
        assert res is not None and res["ok"] is False and res["status"] is None, url


@pytest.mark.parametrize("host", CANONICAL)
async def test_forma_canonica_dice_bloqueado(admin: Client, host: str) -> None:
    _, res = await _try(admin, f"http://{host}:9/x")
    assert res is not None and res["ok"] is False
    assert "bloqueado" in str(res["error"]) and "token" not in str(res["error"])


async def test_la_lista_de_permitidos_es_exacta() -> None:
    """Permitir 127.0.0.1/32 no abre 127.0.0.2 ni el resto de 127/8 ni ::1."""
    for host in ("127.0.0.2", "127.1.2.3", "[::1]", "[::ffff:127.0.0.2]"):
        res = await webhooks.post(
            f"http://{host}:9/", "s", "test", b"{}", allow=("127.0.0.1/32",), timestamp=1
        )
        assert not res.ok and res.status is None, host
        assert "bloqueado" in (res.error or ""), host


@pytest.mark.parametrize("code", [301, 302, 303, 307, 308])
async def test_las_redirecciones_no_se_siguen(code: int) -> None:
    async with Receiver() as target:
        async with Raw(code, {"Location": target.url}) as hop:
            res = await webhooks.post(
                hop.url, "s", "test", b"{}", allow=("127.0.0.1/32",), timestamp=1
            )
        assert target.requests == []
    assert not res.ok and res.status in (None, code)
    assert "redirección" in (res.error or "") and hop.url not in (res.error or "")


async def test_redireccion_a_metadatos_y_a_ruta_relativa() -> None:
    for loc in ("http://169.254.169.254/latest/", "/otra", "//127.0.0.1:1/x", "file:///etc/passwd"):
        async with Raw(302, {"Location": loc}) as hop:
            res = await webhooks.post(
                hop.url, "s", "test", b"{}", allow=("127.0.0.1/32",), timestamp=1
            )
        assert not res.ok, loc
        assert len(hop.requests) == 1  # una sola petición: no hay segunda


@pytest.mark.parametrize(
    "url",
    [
        "ftp://x.example/", "file:///etc/passwd", "gopher://x.example/", "javascript:alert(1)",
        "data:text/plain,hola", "//127.0.0.1/", "http:///x", "http://", "https://[::1",
        "http://exa mple.com/", "http://x.example/\r\nHost: evil", "http://x.example/\x00",
        "http://good@127.0.0.1/", "http://127.0.0.1@good.example/", "http://:@x.example/",
        "http://u:@x.example/", "http://:p@x.example/", "https://x.example/#frag", "",
        " https://x.example/", "https://x.example/ ", "ws://x.example/", "https:x.example",
    ],
)  # fmt: skip
async def test_esquemas_y_formas_invalidas(admin: Client, url: str) -> None:
    r = await admin.post(BASE, json={"name": "x", "url": url})
    assert r.status_code == 422, (url, r.text)
    assert (await admin.get(BASE)).json() == []


async def test_puertos_absurdos_no_rompen(admin: Client) -> None:
    for url in ("http://x.example:99999/", "http://x.example:-1/", "http://x.example:abc/"):
        r = await admin.post(BASE, json={"name": "p", "url": url})
        assert r.status_code in (201, 422), url
        if r.status_code == 201:
            t = await admin.post(f"{BASE}/{r.json()['id']}/test")
            assert t.status_code == 200 and t.json()["ok"] is False
            await admin.delete(f"{BASE}/{r.json()['id']}")


async def test_limite_de_2048_caracteres(admin: Client) -> None:
    head = "https://a.example/?t="
    ok = head + "x" * (2048 - len(head))
    assert len(ok) == 2048
    assert (await admin.post(BASE, json={"name": "ok", "url": ok})).status_code == 201
    r = await admin.post(BASE, json={"name": "largo", "url": ok + "x"})
    assert r.status_code == 422 and ok not in r.text
    r = await admin.post(BASE, json={"name": "enorme", "url": "https://a.example/" + "x" * 200_000})
    assert r.status_code in (413, 422)


async def test_patch_valida_igual_que_el_alta(admin: Client) -> None:
    w = await mk_hook(admin, "https://x.example/ok")
    for bad in ("http://u:p@x.example/", "ftp://x.example/", "https://x.example/#f", ""):
        r = await admin.patch(f"{BASE}/{w['id']}", json={"url": bad})
        assert r.status_code == 422, bad
    r = await admin.patch(f"{BASE}/{w['id']}", json={"url": "http://169.254.169.254/"})
    assert r.status_code in (200, 422)
    t = await admin.post(f"{BASE}/{w['id']}/test")
    assert t.json()["ok"] is False and t.json()["status"] is None


async def test_el_test_de_un_no_admin_no_sale(admin: Client, make_user: MakeClient) -> None:
    ana = await make_user("ana")
    async with Receiver() as rx:
        w = await mk_hook(admin, rx.url)
        assert (await ana.post(f"{BASE}/{w['id']}/test")).status_code == 403
        assert (await ana.patch(f"{BASE}/{w['id']}", json={"url": rx.url})).status_code == 403
    assert rx.requests == []
