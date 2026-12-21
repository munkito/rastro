"""Pruebas adversariales a ciegas de `ip_scope` y `entity.ip_scope` (F5-04)."""

# ruff: noqa: RUF001, S104

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rastro_sdk.machines import EntityView, evaluate, ip_scope, parse


def ev(text: str, value: str) -> bool:
    return evaluate(parse(text), EntityView("t", value))


# ------------------------------------------------------------------ ip_scope

SCOPES = {"public", "private", "loopback", "link_local", "reserved", "multicast"}


@pytest.mark.parametrize(
    ("ip", "scope"),
    [
        ("8.8.8.8", "public"),
        ("10.0.0.1", "private"),
        ("192.168.1.1", "private"),
        ("172.16.0.1", "private"),
        ("127.0.0.1", "loopback"),
        ("127.255.255.254", "loopback"),
        ("169.254.1.1", "link_local"),
        ("224.0.0.1", "multicast"),
        ("239.255.255.250", "multicast"),
        ("240.0.0.1", "reserved"),
        ("255.255.255.255", "reserved"),
        ("::1", "loopback"),
        ("fe80::1", "link_local"),
        ("ff02::1", "multicast"),
        ("fc00::1", "private"),
        ("2001:4860:4860::8888", "public"),
        ("2606:4700::1111", "public"),
    ],
)
def test_ip_scope_known_addresses(ip, scope):
    assert ip_scope(ip) == scope
    assert ev("entity.ip_scope == '" + scope + "'", value=ip) is True


@pytest.mark.parametrize(
    "garbage",
    [
        "",
        " ",
        " 8.8.8.8",
        "8.8.8.8 ",
        "8.8.8.8\n",
        "\n8.8.8.8",
        "8.8.8.8/24",
        "8.8.8.8:80",
        "[::1]",
        "1.2.3",
        "1.2.3.4.5",
        "256.1.1.1",
        "-1.1.1.1",
        "1.1.1.1.",
        "a.b.c.d",
        "::g",
        ":::",
        "1::2::3",
        "example.com",
        "0x7f.0.0.1",
        "127.1",
        "2130706433",
        "１２７.0.0.1",
        "٣.٣.٣.٣",
        "8.8.8.8\x00",
        "8.8.8.8‮",
        "8．8．8．8",
        "localhost",
        "∞",
        "🙂",
        "1" * 3000,
        ":" * 3000,
        "%",
        "::1%",
    ],
)
def test_ip_scope_garbage_is_null(garbage):
    assert ip_scope(garbage) is None
    assert ev("entity.ip_scope == null", value=garbage) is True


@pytest.mark.parametrize(
    "leading",
    ["010.0.0.1", "08.8.8.8", "010.8.8.8", "127.000.000.001", "00.0.0.1", "192.168.001.001"],
)
def test_ip_scope_leading_zeros_are_not_guessed(leading):
    assert ip_scope(leading) is None  # octal o decimal: ambiguo, no se clasifica


@pytest.mark.parametrize(
    "tricky",
    [
        "::ffff:8.8.8.8",
        "::ffff:10.0.0.1",
        "::ffff:127.0.0.1",
        "::ffff:808:808",
        "::8.8.8.8",
        "64:ff9b::8.8.8.8",
        "2002:808:808::",
        "fe80::1%eth0",
        "fe80::1%0",
        "::",
        "0.0.0.0",
        "::1%lo",
        "FE80::1",
        "0:0:0:0:0:0:0:1",
        "::0001",
    ],
)
def test_ip_scope_tricky_forms_return_a_known_scope_or_null(tricky):
    assert ip_scope(tricky) in SCOPES | {None}


def test_ip_scope_mapped_loopback_is_not_called_public():
    for ip in ("::ffff:127.0.0.1", "::ffff:10.0.0.1", "::ffff:169.254.1.1"):
        assert ip_scope(ip) != "public", ip


@settings(max_examples=800, deadline=None)
@given(st.text(max_size=60))
def test_ip_scope_never_raises(text):
    assert ip_scope(text) in SCOPES | {None}
