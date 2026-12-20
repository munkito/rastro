"""Pista sin seguimiento del escaneo F6 (core/imports/apply.py:86): comprimir las evidencias de
un `.rastro` (hasta 200 MiB) no puede bloquear el bucle de eventos del worker."""

import gzip
import threading
from typing import Any

import pytest

from rastro_api.core.imports import apply


async def test_f6sec_lead_evidencias_se_comprimen_fuera_del_bucle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    loop_thread = threading.current_thread()
    seen: list[threading.Thread] = []
    real = gzip.compress

    def spy(data: bytes, *a: Any, **k: Any) -> bytes:
        seen.append(threading.current_thread())
        return real(data, *a, **k)

    monkeypatch.setattr(apply.gzip, "compress", spy)
    out = await apply.compress_evidences({"a": b"uno" * 100, "b": b"dos"})
    assert {k: gzip.decompress(v) for k, v in out.items()} == {"a": b"uno" * 100, "b": b"dos"}
    assert len(seen) == 2 and all(t is not loop_thread for t in seen)
