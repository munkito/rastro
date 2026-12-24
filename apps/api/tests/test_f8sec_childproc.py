"""Pasada dirigida de F8 (`core/childproc.py`): los procesos hijos que leen ficheros y conjuntos
hostiles no heredan los secretos del proceso (clave maestra, URL de la BD y de Redis con su
contraseña), y la memoria que pueden pedir entre todos cabe en el contenedor."""

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from rastro_api.core import childproc
from rastro_api.core.datasets import day_child

SECRETS = {
    "RASTRO_MASTER_KEY": "clave-maestra-secreta",
    "DATABASE_URL": "postgresql://rastro:contrasena-bd@postgres/rastro",
    "REDIS_URL": "redis://:contrasena-redis@redis:6379/0",
    "AWS_SECRET_ACCESS_KEY": "otra",
}
DUMP_ENV = (
    "import json, os, sys; p = sys.stdin.read().strip(); "
    "open(p, 'w').write(json.dumps(dict(os.environ)))"
)


def test_entorno_minimo(monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("LANG", "C.UTF-8")
    env = childproc.child_env()
    assert not set(SECRETS) & set(env)
    assert not any(k.startswith("RASTRO_") for k in env)
    assert env["PATH"] and env["LANG"] == "C.UTF-8" and env["PYTHONDONTWRITEBYTECODE"] == "1"


async def test_el_hijo_no_ve_los_secretos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    out = tmp_path / "env.json"
    res = await childproc.run_child(
        [sys.executable, "-c", DUMP_ENV],
        str(out).encode(),
        timeout=30,
        err_path=tmp_path / "err",
    )
    assert res.returncode == 0, res.err
    seen = json.loads(out.read_text())
    assert not set(SECRETS) & set(seen)
    assert not any(v in json.dumps(seen) for v in SECRETS.values())


async def test_el_hijo_de_urls_for_day_tampoco(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for k, v in SECRETS.items():
        monkeypatch.setenv(k, v)
    seen: dict[str, Any] = {}

    async def fake_exec(*a: Any, **kw: Any) -> Any:
        seen.update(kw.get("env") or {"<heredado>": "todo"})
        raise OSError("sin lanzar")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    job = day_child.DayJob("p", "datasets/x.py:urls_for_day", "2026-12-24", 64)

    async def fetch(url: str) -> bytes:
        return b""

    with pytest.raises(OSError):
        await day_child.urls_in_child(job, fetch, err_path=tmp_path / "e", timeout=5)
    assert seen and "<heredado>" not in seen
    assert not set(SECRETS) & set(seen)


# --- memoria: lo que piden los hijos a la vez cabe en el presupuesto ----------------------

SLEEP = (
    "import sys, time; p = sys.stdin.read().strip(); t0 = time.time(); time.sleep(0.4); "
    "open(p, 'w').write(f'{t0} {time.time()}')"
)


async def _timed(tmp: Path, name: str, mem_mb: int) -> tuple[float, float]:
    out = tmp / name
    res = await childproc.run_child(
        [sys.executable, "-c", SLEEP],
        str(out).encode(),
        timeout=30,
        err_path=tmp / f"{name}.err",
        mem_mb=mem_mb,
    )
    assert res.returncode == 0, res.err
    a, b = out.read_text().split()
    return float(a), float(b)


async def test_dos_hijos_que_no_caben_juntos_van_uno_tras_otro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(childproc, "BUDGET", childproc.ChildBudget(100))
    (s1, e1), (s2, e2) = await asyncio.gather(_timed(tmp_path, "a", 60), _timed(tmp_path, "b", 60))
    assert s2 >= e1 or s1 >= e2  # nunca a la vez
    assert childproc.BUDGET.free == 100


async def test_los_que_caben_van_a_la_vez_y_uno_enorme_va_solo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(childproc, "BUDGET", childproc.ChildBudget(100))
    (s1, e1), (s2, e2) = await asyncio.gather(_timed(tmp_path, "a", 40), _timed(tmp_path, "b", 40))
    assert s2 < e1 and s1 < e2  # se solapan
    t = time.time()
    await _timed(tmp_path, "c", 10_000)  # más que todo el presupuesto: solo, pero no se queda
    assert time.time() - t < 20 and childproc.BUDGET.free == 100


async def test_cancelar_mientras_espera_no_pierde_memoria(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(childproc, "BUDGET", childproc.ChildBudget(100))
    first = asyncio.ensure_future(_timed(tmp_path, "a", 100))
    await asyncio.sleep(0.1)
    waiting = asyncio.ensure_future(_timed(tmp_path, "b", 100))
    await asyncio.sleep(0.1)
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    await first
    assert childproc.BUDGET.free == 100


def test_el_presupuesto_cabe_en_el_worker() -> None:
    """Contenedor del worker de 1 GiB: los hijos a la vez y el propio worker, con holgura."""
    assert childproc.CHILD_MEM_BUDGET_MB + childproc.WORKER_SELF_MB <= 1024
    assert childproc.WORKER_SELF_MB >= 320
