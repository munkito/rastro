"""Escaneo de F6b-2 (F2): comparar huellas no bloquea el bucle de eventos del worker."""

import threading

import respx
from test_wappalyzer import _site
from webtech_tests_helpers import WAPP, run_wapp, spec


@respx.mock
async def test_detect_and_html_parsing_run_off_the_event_loop() -> None:
    _site(respx.mock)
    loop_thread = threading.get_ident()
    seen: list[int] = []
    g = spec(WAPP).func.__globals__
    real = g["detect"]

    def spy(*a: object, **kw: object) -> object:
        seen.append(threading.get_ident())
        return real(*a, **kw)

    g["detect"] = spy
    try:
        out, _ = await run_wapp()
    finally:
        g["detect"] = real
    assert out, "sigue detectando"
    assert seen and all(t != loop_thread for t in seen), "detect corrió en el hilo del bucle"
