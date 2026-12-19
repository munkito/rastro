"""Base jurídica (F2-10) y disclaimer de transforms con datos personales (F2.md, SYSTEM_DESIGN §2.5)."""

from datetime import UTC, datetime, timedelta

import pytest
from helpers import add_member, audit_entries, iso
from transform_fixtures import DNS_T, PD_T

BALANCING = (
    "Ponderación de intereses legítimos suficientemente larga para pasar la validación del caso."
)


def detail(r):
    return r.json().get("detail")


def rejected(admin, case_id):
    return audit_entries(admin, case_id=case_id, action="transform.rejected")


@pytest.fixture
def fresh(tg, make_user, analyst):
    """Editor sin ningún disclaimer aceptado (la aceptación es por usuario y persiste entre pruebas)."""
    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    return u


def set_case(api, tg, **fields):
    r = api.patch(f"/api/cases/{tg.case['id']}", json=fields)
    assert r.status_code == 200, r.text


# --- F2-10: base jurídica ---


def test_personal_data_in_closed_case_is_403_and_audited(tg, admin, analyst):
    """F2-10: un transform con personal_data en un caso cerrado da 403 legal_basis_required y queda en auditoría."""
    set_case(analyst.api, tg, status="closed")
    r = tg.launch(PD_T, disclaimer_accepted=True)
    assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text
    rej = rejected(admin, tg.case["id"])
    assert rej, "falta la entrada de auditoría del rechazo"
    e = rej[0]
    assert e["actor"] == analyst.username and e["target"] == PD_T and e["case_id"] == tg.case["id"]


def test_rejection_creates_no_run(tg, analyst):
    """F2-10: el rechazo por base jurídica no crea ejecución ni entrada transform.run."""
    set_case(analyst.api, tg, status="closed")
    before = tg.n_runs_audited()
    assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 403
    assert tg.n_runs_audited() == before


def test_expired_review_date_is_403_and_audited(make_tg, admin):
    """F2-10: una revisión vencida (fecha pasada) en un caso abierto rechaza personal_data."""
    t = make_tg()
    set_case(t.g.api, t, review_date=iso(-1))
    r = t.launch(PD_T, disclaimer_accepted=True)
    assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text
    assert rejected(admin, t.case["id"])


def test_very_old_review_date_is_403(tg, analyst):
    """F2-10: una revisión vencida hace años también rechaza."""
    set_case(analyst.api, tg, review_date="2000-01-01")
    r = tg.launch(PD_T, disclaimer_accepted=True)
    assert r.status_code == 403 and detail(r) == "legal_basis_required", r.text


def test_review_due_today_is_not_expired(tg, analyst):
    """F2-10 (interpretación): una revisión con fecha de hoy aún no está vencida."""
    set_case(analyst.api, tg, review_date=datetime.now(UTC).date().isoformat())
    r = tg.launch(PD_T, disclaimer_accepted=True)
    assert r.status_code == 202, r.text


def test_far_future_review_is_ok(tg, analyst):
    """F2-10: con la revisión vigente se acepta."""
    set_case(
        analyst.api, tg, review_date=(datetime.now(UTC).date() + timedelta(days=3000)).isoformat()
    )
    assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 202


def test_reopening_and_renewing_review_restores_access(tg, analyst):
    """F2-10: al reabrir el caso y renovar la revisión se puede volver a lanzar."""
    set_case(analyst.api, tg, status="closed")
    assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 403
    set_case(analyst.api, tg, status="open", review_date=iso(10))
    assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 202


def test_non_personal_transform_is_not_blocked_by_legal_basis(tg, analyst):
    """F2-10: el control solo afecta a personal_data; un transform sin ellos no devuelve legal_basis_required."""
    set_case(analyst.api, tg, status="closed")
    r = tg.launch(DNS_T)
    assert detail(r) != "legal_basis_required", r.text


def test_expired_review_non_personal_transform_not_blocked(tg, analyst):
    """F2-10: con revisión vencida un transform sin datos personales no se rechaza por base jurídica."""
    set_case(analyst.api, tg, review_date="2001-01-01")
    r = tg.launch(DNS_T)
    assert detail(r) != "legal_basis_required", r.text


@pytest.mark.parametrize(
    "basis", ["consent", "legal_obligation", "public_interest", "internal_security"]
)
def test_every_valid_basis_allows_personal_data_while_open(make_tg, basis):
    """F2-10: con cualquier base jurídica válida y el caso al día, personal_data se acepta."""
    t = make_tg(legal_basis=basis)
    assert t.launch(PD_T, disclaimer_accepted=True).status_code == 202


def test_legitimate_interest_with_balancing_allows_personal_data(make_tg):
    """F2-10: interés legítimo con ponderación escrita se acepta."""
    t = make_tg(legal_basis="legitimate_interest", balancing_text=BALANCING)
    assert t.launch(PD_T, disclaimer_accepted=True).status_code == 202


def test_batch_with_closed_case_rejects_before_creating_jobs(tg, analyst):
    """F2-10: con varias entidades y caso cerrado se rechaza todo el lote, sin jobs."""
    set_case(analyst.api, tg, status="closed")
    r = tg.launch(PD_T, eids=[tg.dom, tg.dom2], disclaimer_accepted=True)
    assert r.status_code == 403, r.text
    assert tg.n_runs_audited() == 0


def test_legal_rejection_is_checked_before_disclaimer_can_be_bypassed(tg, analyst, make_user):
    """F2-10: aceptar el disclaimer no salta el control de base jurídica (403 incluso aceptado)."""
    set_case(analyst.api, tg, status="closed")
    for flag in (True, False):
        r = tg.launch(PD_T, disclaimer_accepted=flag)
        assert r.status_code in (403, 428), r.text
    assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 403


def test_each_legal_rejection_is_audited_once(tg, admin, analyst):
    """F2-10: tres intentos rechazados dejan tres entradas (no se agrupan ni se pierden)."""
    set_case(analyst.api, tg, status="closed")
    for _ in range(3):
        assert tg.launch(PD_T, disclaimer_accepted=True).status_code == 403
    assert len(rejected(admin, tg.case["id"])) == 3


def test_rejected_audit_entry_has_no_secrets_or_entity_values(tg, admin, analyst):
    """F2-10 / RNF-09: la entrada de rechazo no arrastra valores de entidades ni cookies."""
    set_case(analyst.api, tg, status="closed")
    tg.launch(PD_T, disclaimer_accepted=True)
    text = str(rejected(admin, tg.case["id"]))
    assert "example.com" not in text and analyst.api.cookie not in text


# --- disclaimer ---


def test_disclaimer_required_without_flag(tg, fresh):
    """F2: personal_data/disclaimer sin aceptar es 428 disclaimer_required con el texto en `info`, y sin ejecución."""
    r = tg.launch(PD_T, api=fresh.api)
    assert r.status_code == 428 and detail(r) == "disclaimer_required", r.text
    assert len(r.json().get("info", "")) > 20
    assert tg.n_runs_audited() == 0


@pytest.mark.parametrize("flag", [None, [], {}, "no", 2, "quizá"])
def test_nonsense_disclaimer_flag_never_counts_as_accepted(tg, fresh, flag):
    """F2: valores raros en disclaimer_accepted no cuentan como aceptación (422 o 428)."""
    r = tg.launch(PD_T, api=fresh.api, disclaimer_accepted=flag)
    assert r.status_code in (422, 428), r.text
    assert tg.n_runs_audited() == 0


def test_disclaimer_accepted_once_per_user(tg, fresh):
    """F2: tras aceptarlo una vez, las siguientes ejecuciones del mismo usuario no lo piden."""
    u = fresh
    me = lambda: next(t for t in u.api.get("/api/transforms").json() if t["id"] == PD_T)  # noqa: E731
    assert me()["disclaimer_accepted"] is False
    assert tg.launch(PD_T, api=u.api).status_code == 428
    assert tg.launch(PD_T, api=u.api, disclaimer_accepted=True).status_code == 202
    assert me()["disclaimer_accepted"] is True
    assert tg.launch(PD_T, api=u.api).status_code == 202
    assert tg.launch(PD_T, api=u.api, disclaimer_accepted=False).status_code == 202


def test_disclaimer_acceptance_is_per_user(tg, make_user, analyst):
    """F2: que un usuario lo acepte no lo acepta por los demás."""
    from helpers import add_member

    a, b = make_user("analyst"), make_user("analyst")
    for u in (a, b):
        add_member(analyst.api, tg.case["id"], u.id, "editor")
    assert tg.launch(PD_T, api=a.api, disclaimer_accepted=True).status_code == 202
    assert tg.launch(PD_T, api=b.api).status_code == 428
    t = next(t for t in b.api.get("/api/transforms").json() if t["id"] == PD_T)
    assert t["disclaimer_accepted"] is False


def test_acceptance_is_audited_once(tg, admin, make_user, analyst):
    """F2: la aceptación del disclaimer se audita una sola vez, con el usuario y el transform."""
    from helpers import add_member

    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    for _ in range(3):
        assert tg.launch(PD_T, api=u.api, disclaimer_accepted=True).status_code == 202
    mine = [
        e
        for e in audit_entries(admin, actor=u.username)
        if "disclaimer" in e["action"] and e["target"] == PD_T
    ]
    assert len(mine) == 1, mine


def test_failed_attempts_do_not_record_acceptance(tg, make_user, analyst):
    """F2: un lanzamiento rechazado (p. ej. 422) con disclaimer_accepted=true no marca el texto como aceptado."""
    from helpers import add_member

    u = make_user("analyst")
    add_member(analyst.api, tg.case["id"], u.id, "editor")
    r = tg.launch(PD_T, api=u.api, disclaimer_accepted=True, limit=13)
    assert r.status_code == 422, r.text
    t = next(t for t in u.api.get("/api/transforms").json() if t["id"] == PD_T)
    assert t["disclaimer_accepted"] is False
    assert tg.launch(PD_T, api=u.api).status_code == 428


def test_viewer_cannot_accept_disclaimer(tg, make_user, analyst):
    """RBAC: un viewer del caso no puede lanzar ni aceptar el disclaimer."""
    from helpers import add_member

    v = make_user("analyst")
    add_member(analyst.api, tg.case["id"], v.id, "viewer")
    assert tg.launch(PD_T, api=v.api, disclaimer_accepted=True).status_code == 403
    t = next(t for t in v.api.get("/api/transforms").json() if t["id"] == PD_T)
    assert t["disclaimer_accepted"] is False


def test_transform_without_disclaimer_ignores_the_flag(tg):
    """F2: un transform sin disclaimer no pide aceptación (202 con y sin la marca)."""
    assert tg.launch(DNS_T).status_code == 202
    assert tg.launch(DNS_T, disclaimer_accepted=True).status_code == 202


def test_disclaimer_text_is_in_catalog(tg):
    """F2: el catálogo expone el texto del disclaimer para que el cliente lo muestre."""
    t = next(t for t in tg.g.api.get("/api/transforms").json() if t["id"] == PD_T)
    assert t["personal_data"] is True and t["disclaimer"]
