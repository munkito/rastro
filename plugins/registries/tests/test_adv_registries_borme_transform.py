"""Adversarial F6b1-22/F6b1-09 (BORME): el transform `registries.borme.company` sobre el conjunto.

Los registros salen del analizador declarado (adv_borme_helpers) y se cargan en FakeContext.
"""

from datetime import UTC, datetime, timedelta

import pytest
from adv_borme_helpers import acts, art, doc, parse
from adv_registries_helpers import SPECS, run_or_reject, run_transform

from rastro_sdk.datasets import DatasetAccessError
from rastro_sdk.testing import FakeContext

TID = "registries.borme.company"


def _ctx(body: str, **load: object) -> FakeContext:
    ctx = FakeContext()
    ctx.datasets.load("registries.borme", parse(doc(body)), **load)  # type: ignore[arg-type]
    return ctx


async def test_acts_property_capped_at_fifty() -> None:
    """F6b1-22: 300 anuncios de la misma empresa dejan como mucho 50 actos en la propiedad."""
    body = "".join(
        art(i, "ACME SL", "Nombramientos. Adm. Unico: PEREZ JUAN.") for i in range(1, 301)
    )
    out, _, _ = await run_transform(TID, "ACME SL", ctx=_ctx(body))
    company = [o for o in out if o.type_id != "rastro.Person"]
    assert company
    assert all(len(o.properties.get("borme_acts", [])) <= 50 for o in company)


async def test_cessation_is_never_labelled_as_appointment() -> None:
    """F6b1-22: quien cesa no sale como «nombramiento»; quien se nombra, tampoco como cese."""
    body = art(
        1, "ACME SL", "Ceses/Dimisiones. Adm. Unico: SALE UNO. Nombramientos. Auditor: ENTRA DOS."
    )
    out, _, _ = await run_transform(TID, "ACME SL", ctx=_ctx(body))
    labels = {o.value: o.link_label for o in out if o.type_id == "rastro.Person"}
    assert labels["ENTRA DOS"].startswith("nombramiento")
    assert not labels["SALE UNO"].startswith("nombramiento")


async def test_company_appointee_is_not_a_person() -> None:
    """F6b1-22: un administrador que es sociedad no se crea como `rastro.Person`."""
    body = art(1, "ACME SL", "Nombramientos. Adm. Unico: HOLDING FALSO SL.")
    out, _, _ = await run_transform(TID, "ACME SL", ctx=_ctx(body))
    assert not [o for o in out if o.type_id == "rastro.Person" and o.value == "HOLDING FALSO SL"]


async def test_unrelated_company_gets_no_people() -> None:
    """F6b1-22: una empresa que no está en el conjunto no recibe personas de otra."""
    body = art(1, "ACME SL", "Nombramientos. Adm. Unico: PEREZ JUAN.")
    out, _, _ = await run_transform(TID, "Totalmente Otra Sociedad Anonima", ctx=_ctx(body))
    assert not [o for o in out if o.type_id == "rastro.Person"]


async def test_other_acts_do_not_create_people() -> None:
    """F6b1-22: un anuncio que solo trae texto no entendido no inventa personas."""
    body = art(1, "ACME SL", "Fe de erratas. Texto sin estructura ninguna.")
    out, _, _ = await run_transform(TID, "ACME SL", ctx=_ctx(body))
    assert not [o for o in out if o.type_id == "rastro.Person"]
    assert any(a["type"] == "other" for r in parse(doc(body)) for a in acts(r))


async def test_dataset_not_downloaded_names_the_dataset() -> None:
    """F6b1-09: sin descargar el conjunto, el error lo dice y no hay peticiones."""
    _, seen, exc = await run_or_reject(TID, "ACME SL")
    assert exc is not None and "registries.borme" in str(exc)
    assert not seen


async def test_stale_dataset_warns_with_data_date() -> None:
    """F6b1-09: con más de tres intervalos sin actualizar, avisa con la fecha de los datos."""
    when = datetime(2024, 1, 2, 12, tzinfo=UTC)
    ctx = _ctx(
        art(1, "ACME SL", "Nombramientos. Adm. Unico: PEREZ JUAN."),
        generation_at=when - timedelta(days=30),
    )
    ctx.datasets.mark_stale("registries.borme")
    await run_transform(TID, "ACME SL", ctx=ctx)
    warns = [m for lvl, m in ctx.logs if lvl == "warning"]
    assert warns, "sin aviso de datos obsoletos"
    assert any("2023" in m for m in warns), f"el aviso no lleva la fecha de los datos: {warns}"


async def test_reads_only_declared_dataset() -> None:
    """F6b1-09: el transform pide solo `registries.borme`; con otro permitido, falla el acceso."""
    ctx = _ctx(art(1, "ACME SL", "Nombramientos. Adm. Unico: A B."))
    ctx.datasets.allowed = {"registries.sec_tickers"}
    with pytest.raises(DatasetAccessError):
        await run_transform(TID, "ACME SL", ctx=ctx)


def test_borme_company_is_personal_data_with_unofficial_notice() -> None:
    """F6b1-22: `personal_data`, fuente con atribución del BOE y aviso de no oficial."""
    spec = SPECS[TID]
    assert spec.personal_data is True
    assert spec.datasets == ("registries.borme",)
    assert "no son oficiales" in (spec.disclaimer or "").lower() or "oficial" in (
        spec.disclaimer or ""
    )


@pytest.mark.parametrize("name", ["", "   ", "\n", "A", "!!!", "ñ" * 10_000, "شركة", "\U0001f680"])
async def test_extreme_company_names(name: str) -> None:
    """F6b1-22: nombres extremos: rechazo claro o sin personas; nunca fallo interno."""
    ctx = _ctx(art(1, "ACME SL", "Nombramientos. Adm. Unico: PEREZ JUAN."))
    out, _, _ = await run_or_reject(TID, name, ctx=ctx)
    assert not [o for o in out if o.type_id == "rastro.Person"]
