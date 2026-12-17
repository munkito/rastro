"""Límite de intentos fallidos (F0-04, RNF-01). Estas pruebas se ejecutan las últimas (bloquean la IP de pruebas 5 min)."""

import pytest
from helpers import login, rand_ip, rand_name, rand_password

pytestmark = pytest.mark.ip_lockout


def first_429(fn, max_attempts=14):
    for i in range(1, max_attempts + 1):
        r = fn(i)
        if r.status_code == 429:
            return i, r
    return None, None


def test_per_user_limit_after_10_failures_locks_even_correct_password(make_user):
    """F0-04: a partir de 10 fallos por usuario en 5 min, 429 rate_limited, incluso con la contraseña correcta."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): el límite por usuario era global y
    # dejaba a cualquiera bloquear cualquier cuenta, admin incluido (F1). Ahora cuenta por par
    # (usuario, IP): los 10 fallos se hacen desde una IP fija y el bloqueo, también con la
    # contraseña correcta, se exige desde esa IP. Se añade que el dueño entra desde otra IP.
    u = make_user(do_login=False)
    attacker = rand_ip()
    n, r = first_429(lambda i: login(u.username, f"mala-{i}-xxxxxxxx", xff=attacker)[0])
    assert n is not None and n <= 12, f"nunca hubo 429 (n={n})"
    assert n >= 10, f"el límite saltó demasiado pronto (intento {n}) o por IP compartida"
    assert r.json()["detail"] == "rate_limited"
    ok, _ = login(u.username, u.password, xff=attacker)
    assert ok.status_code == 429, "la contraseña correcta saltó el bloqueo"
    owner, _ = login(u.username, u.password, xff="198.51.100.77")
    assert owner.status_code == 200, "el atacante dejó al usuario sin poder entrar desde su IP"


def test_unknown_username_is_rate_limited_like_a_real_one(make_user):
    """F0-04: el límite también aplica a usuarios inexistentes en el mismo intento que a uno real (no revela existencia)."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): con el límite por (usuario, IP) de
    # F1, cada serie llega desde su propia IP fija; con IPs aleatorias nunca saltaría.
    real = make_user(do_login=False)
    ghost = rand_name("fantasma")
    ip_real, ip_ghost = rand_ip(), "198.51.100.78"
    n_real, _ = first_429(lambda i: login(real.username, "mala-contraseña-1", xff=ip_real)[0])
    n_ghost, _ = first_429(lambda i: login(ghost, "mala-contraseña-1", xff=ip_ghost)[0])
    assert n_real is not None and n_ghost is not None, (n_real, n_ghost)
    assert abs(n_real - n_ghost) <= 1, f"umbral distinto: real={n_real} fantasma={n_ghost}"


def test_rate_limit_not_bypassed_by_username_variants(make_user):
    """F0-04: variantes del mismo usuario (mayúsculas, espacios) no reinician el contador ni entran."""
    # Ajuste explicado (auditoría de seguridad, 17/12/2026): los fallos y las variantes salen
    # de la misma IP fija, porque el contador es ahora por par (usuario, IP) (F1).
    u = make_user(do_login=False)
    ip = "198.51.100.79"
    for i in range(12):
        login(u.username, f"mala-{i}-xxxxxxxx", xff=ip)
    for v in (u.username.upper(), u.username + " ", " " + u.username, u.username + "\u200b"):
        r, _ = login(v, u.password, xff=ip)
        assert r.status_code in (401, 422, 429)


def test_per_ip_limit_with_rotating_usernames():
    """F0-04: 10+ fallos desde la misma IP con usuarios distintos (relleno de credenciales) terminan en 429."""
    n, r = first_429(
        lambda i: login(rand_name("spray"), rand_password(), xff=False)[0], max_attempts=30
    )
    assert n is not None and n <= 14, "no hay límite por IP con usuarios rotados"
    assert r.json()["detail"] == "rate_limited"
