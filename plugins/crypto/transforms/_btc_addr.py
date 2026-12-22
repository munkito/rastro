"""Validación local de direcciones Bitcoin de la red principal, antes de hacer ninguna petición.

Acepta base58check (P2PKH `1…` y P2SH `3…`) y bech32 / bech32m (`bc1…`, BIP 173 y 350), con su
suma de control. Una dirección con la suma mala no se envía a ninguna API.
"""

import hashlib

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BECH32_CONST, BECH32M_CONST = 1, 0x2BC830A3
GEN = (0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)
HRP = "bc"
MAX_LEN = 90


def _base58check(addr: str) -> bool:
    num = 0
    for ch in addr:
        pos = B58.find(ch)
        if pos < 0:
            return False
        num = num * 58 + pos
    if num.bit_length() > 25 * 8:
        return False
    raw = num.to_bytes(25, "big")
    if len(addr) - len(addr.lstrip("1")) != len(raw) - len(raw.lstrip(b"\0")):
        return False  # cada «1» inicial es un byte cero
    if raw[0] not in (0x00, 0x05):  # P2PKH o P2SH de la red principal
        return False
    return hashlib.sha256(hashlib.sha256(raw[:21]).digest()).digest()[:4] == raw[21:]


def _polymod(values: list[int]) -> int:
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            if (top >> i) & 1:
                chk ^= GEN[i]
    return chk


def _convert_8(data: list[int]) -> list[int] | None:
    """5 bits → 8 bits sin relleno distinto de cero (BIP 173)."""
    acc = bits = 0
    out: list[int] = []
    for v in data:
        acc = ((acc << 5) | v) & 0xFFFF
        bits += 5
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
    if bits >= 5 or acc & ((1 << bits) - 1):
        return None
    return out


def _bech32(addr: str) -> bool:
    if len(addr) > MAX_LEN or (addr != addr.lower() and addr != addr.upper()):
        return False
    addr = addr.lower()
    hrp, sep, rest = addr.rpartition("1")
    if not sep or hrp != HRP or len(rest) < 7 or any(c not in BECH32 for c in rest):
        return False
    data = [BECH32.index(c) for c in rest]
    const = _polymod([ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + data)
    version, program = data[0], _convert_8(data[1:-6])
    if program is None or not 2 <= len(program) <= 40 or version > 16:
        return False
    if version == 0:
        return const == BECH32_CONST and len(program) in (20, 32)
    return const == BECH32M_CONST


def is_valid_btc_address(addr: str) -> bool:
    """True si es una dirección Bitcoin de la red principal con suma de control correcta."""
    if not addr.isascii() or not addr.isprintable() or " " in addr:
        return False
    if addr[:1] in "13" and 26 <= len(addr) <= 35:
        return _base58check(addr)
    return addr[:3].lower() == "bc1" and _bech32(addr)


def normalize(addr: str) -> str:
    """bech32 va en minúsculas; base58 distingue mayúsculas."""
    return addr.lower() if addr[:3].lower() == "bc1" else addr
