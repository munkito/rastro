"""Pacing de Nominatim: tope de espera y devolución del hueco al cancelar (F10)."""

import asyncio

import pytest
from geo_tests_helpers import TO_LOC, spec

nm = spec(TO_LOC).func.__globals__["nm"]


async def test_wait_beyond_cap_is_refused_and_slot_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def hang(seconds: float) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(nm, "sleep", hang)
    await nm._wait_turn()
    waiters = [asyncio.create_task(nm._wait_turn()) for _ in range(int(nm.MAX_WAIT))]
    await asyncio.sleep(0)
    before = nm._next_slot
    with pytest.raises(nm.SourceError, match="saturado"):
        await nm._wait_turn()
    assert nm._next_slot == before
    for t in waiters:
        t.cancel()
    await asyncio.gather(*waiters, return_exceptions=True)


async def test_cancelled_wait_gives_the_slot_back(monkeypatch: pytest.MonkeyPatch) -> None:
    started = asyncio.Event()

    async def hang(seconds: float) -> None:
        started.set()
        await asyncio.sleep(3600)

    await nm._wait_turn()  # primer hueco: sin espera
    monkeypatch.setattr(nm, "sleep", hang)
    before = nm._next_slot
    task = asyncio.create_task(nm._wait_turn())
    await started.wait()
    assert nm._next_slot == before + nm.MIN_INTERVAL
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert nm._next_slot == before


async def test_cancelled_wait_with_newer_reservation_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started = asyncio.Event()

    async def hang(seconds: float) -> None:
        started.set()
        await asyncio.sleep(3600)

    await nm._wait_turn()
    monkeypatch.setattr(nm, "sleep", hang)
    first = asyncio.create_task(nm._wait_turn())
    await started.wait()
    second = asyncio.create_task(nm._wait_turn())
    await asyncio.sleep(0)
    top = nm._next_slot
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    assert nm._next_slot == top  # la reserva posterior sigue vigente
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
