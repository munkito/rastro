"""Protección SSRF del cliente HTTP común (F2-11), separada de `http.py` por tamaño (F6b-1).

- Rangos prohibidos y `is_blocked` (funciones puras).
- `_PinnedBackend`: resuelve una vez, comprueba **todas** las IP y conecta a una IP comprobada
  (sin segunda resolución: un DNS que cambia de respuesta no cuela una IP interna).
- `_PinnedTransport`: el transporte de httpx que usa ese backend, sin proxies.

`http.py` lo reexporta todo: los llamadores siguen importando de allí.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Iterable, Sequence

import httpcore
import httpx

Resolver = Callable[[str, int], Awaitable[list[str]]]
IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

# Rangos prohibidos además de todo lo que `ipaddress` no considera global.
_BLOCKED: tuple[IPNetwork, ...] = tuple(
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "255.255.255.255/32",
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
    )
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")


class BlockedAddress(Exception):
    """Destino prohibido: esquema no http(s) o IP interna, reservada o no global."""

    def __init__(self, host: str, ip: str | None = None, reason: str = "destino prohibido") -> None:
        self.host = host
        self.ip = ip
        where = f"{host} ({ip})" if ip and ip != host else host
        super().__init__(f"{reason}: {where}")


def _embedded_v4(addr: IPAddress) -> ipaddress.IPv4Address | None:
    """IPv4 incrustada en una IPv6 (IPv4-mapped, NAT64 64:ff9b::/96 o 6to4 2002::/16)."""
    if not isinstance(addr, ipaddress.IPv6Address):
        return None
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped
    if addr in _NAT64:
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
    return addr.sixtofour


def _parse_allow(allow: Iterable[str]) -> tuple[IPNetwork, ...]:
    """Valida los CIDR permitidos por el admin (ValueError si alguno no lo es)."""
    return tuple(ipaddress.ip_network(cidr.strip(), strict=False) for cidr in allow)


def _blocked(addr: IPAddress, allow: Sequence[IPNetwork]) -> bool:
    embedded = _embedded_v4(addr)
    candidates: list[IPAddress] = [addr] if embedded is None else [addr, embedded]
    if any(c.version == n.version and c in n for c in candidates for n in allow):
        return False
    # Con una IPv4 incrustada decide la IPv4: es a ella a la que se acaba llegando.
    target = embedded if embedded is not None else addr
    return not target.is_global or any(
        target.version == n.version and target in n for n in _BLOCKED
    )


def is_blocked(ip: str, allow: Sequence[str] = ()) -> bool:
    """True si la IP está prohibida. Lo que no es una IP válida (o lleva zona) se bloquea."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return _blocked(addr, _parse_allow(allow))


# ---------------------------------------------------------------- transporte con IP fijada


async def _default_resolver(host: str, port: int) -> list[str]:
    """getaddrinfo en un hilo (lo hace el bucle de asyncio)."""
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _literal_ip(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return None


class _PinnedBackend(httpcore.AsyncNetworkBackend):
    """Resuelve una vez, comprueba todas las IP y conecta solo a una IP comprobada."""

    def __init__(
        self, resolver: Resolver, allow: Sequence[IPNetwork], inner: httpcore.AsyncNetworkBackend
    ) -> None:
        self._resolver = resolver
        self._allow = allow
        self._inner = inner

    async def _checked_ips(self, host: str, port: int) -> list[str]:
        literal = _literal_ip(host)
        if literal is not None:
            raw = [str(literal)]
        else:
            try:
                raw = await self._resolver(host, port)
            except (OSError, UnicodeError) as exc:
                raise httpcore.ConnectError(f"no se pudo resolver {host}") from exc
        ips: list[str] = []
        for ip in raw:
            try:
                addr = ipaddress.ip_address(ip)
            except ValueError:  # incluye IPv6 con zona (fe80::1%eth0)
                raise BlockedAddress(host, ip) from None
            if _blocked(addr, self._allow):
                raise BlockedAddress(host, str(addr))
            if str(addr) not in ips:
                ips.append(str(addr))
        if not ips:
            raise httpcore.ConnectError(f"{host} no tiene direcciones")
        return ips

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        last: Exception | None = None
        for ip in await self._checked_ips(host, port):
            try:
                return await self._inner.connect_tcp(
                    ip,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last = exc
        assert last is not None
        raise last

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109 (firma de httpcore)
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise BlockedAddress(path, None, "sockets unix no permitidos")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedTransport(httpx.AsyncHTTPTransport):
    """`AsyncHTTPTransport` cuyo pool conecta a través de `_PinnedBackend` (sin proxies)."""

    def __init__(self, backend: _PinnedBackend) -> None:
        super().__init__(trust_env=False)
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=100,
            max_keepalive_connections=20,
            keepalive_expiry=5.0,
            network_backend=backend,
        )
