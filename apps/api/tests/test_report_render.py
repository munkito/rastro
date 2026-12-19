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
