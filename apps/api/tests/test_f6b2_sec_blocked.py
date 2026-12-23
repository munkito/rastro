"""Escaneo de F6b-2 (F4): un destino bloqueado no dice al analista que el nombre es interno."""

from rastro_worker.execute import blocked_error


def test_blocked_host_looks_like_any_connection_failure_for_normal_transforms() -> None:
    msg = blocked_error("intranet.corp.example", remote=False)
    assert msg == "no se pudo contactar con intranet.corp.example"
    assert "bloquead" not in msg


def test_remote_servers_keep_the_specific_message() -> None:
    # los servidores remotos y TRX solo los configura un administrador
    assert blocked_error("10.0.0.5", remote=True) == "destino bloqueado: 10.0.0.5"
