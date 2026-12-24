"""F3: el informe se compone en un proceso que se mata al vencer el plazo."""

import asyncio
import os
import sys
import textwrap
from pathlib import Path

import pytest

from rastro_sdk.formats import ExportGraph
from rastro_sdk.reports import ReportData
from rastro_worker.report_render import RenderFailed, render_report


def data() -> ReportData:
    graph = ExportGraph(name="g", case_name="c", entities=[], links=[], provenance={}, types={})
    return ReportData(case={}, graph=graph, author="a", generated_at="2026-12-19T00:00:00Z")


def script(tmp_path: Path, body: str) -> list[str]:
    path = tmp_path / "child.py"
    path.write_text(textwrap.dedent(body))
    return [sys.executable, str(path)]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # un zombi sin recoger también cuenta como vivo para esta prueba
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError:
        return False


async def test_al_vencer_el_plazo_el_hijo_muere(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    argv = script(
        tmp_path,
        f"""
        import os, time
        open({str(pidfile)!r}, "w").write(str(os.getpid()))
        time.sleep(60)
        """,
    )
    with pytest.raises(TimeoutError):
        await render_report("x.y", data(), 1.0, argv)
    assert not alive(int(pidfile.read_text()))


async def test_si_se_cancela_el_hijo_muere(tmp_path: Path) -> None:
    pidfile = tmp_path / "pid"
    argv = script(
        tmp_path,
        f"""
        import os, time
        open({str(pidfile)!r}, "w").write(str(os.getpid()))
        time.sleep(60)
        """,
    )
    task = asyncio.create_task(render_report("x.y", data(), 30.0, argv))
    for _ in range(100):
        await asyncio.sleep(0.1)
        if pidfile.exists() and pidfile.read_text():
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not alive(int(pidfile.read_text()))


async def test_salida_del_hijo_y_error(tmp_path: Path) -> None:
    ok = script(tmp_path, "import sys; sys.stdin.buffer.read(); sys.stdout.buffer.write(b'%PDF')")
    assert await render_report("x.y", data(), 10.0, ok) == b"%PDF"
    bad = script(tmp_path, "import sys; sys.exit(3)")
    with pytest.raises(RenderFailed):
        await render_report("x.y", data(), 10.0, bad)


async def test_el_pickle_se_hace_con_el_turno_y_no_queda_copia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F7: nada de serializar mientras se espera turno, ni dos copias completas en el padre."""
    import gc
    import pickle
    import weakref

    import rastro_worker.report_render as rr

    calls: list[int] = []
    real = pickle.dumps
    monkeypatch.setattr(rr.pickle, "dumps", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    d = data()
    ref = weakref.ref(d)
    box = [d]
    del d
    await rr._SLOTS.acquire()
    task = asyncio.create_task(
        rr.render_report(
            "x.y", box, 5.0, [sys.executable, "-c", "import sys; sys.stdin.buffer.read()"]
        )  # type: ignore[arg-type]
    )
    await asyncio.sleep(0.2)
    assert calls == [] and box  # esperando turno: ni serializado ni soltado
    rr._SLOTS.release()
    await task
    gc.collect()
    assert calls == [1] and ref() is None


async def test_el_hijo_no_hereda_secretos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pasada dirigida de F8: el hijo que pinta el informe no ve la clave maestra ni las URL."""
    monkeypatch.setenv("RASTRO_MASTER_KEY", "secreto-de-prueba")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secreto@h/db")
    spy = script(
        tmp_path,
        """
        import os, sys
        sys.stdin.buffer.read()
        seen = [k for k in ("RASTRO_MASTER_KEY", "DATABASE_URL") if k in os.environ]
        sys.stdout.buffer.write(",".join(seen).encode() or b"none")
        """,
    )
    assert await render_report("x.y", data(), 10.0, spy) == b"none"
