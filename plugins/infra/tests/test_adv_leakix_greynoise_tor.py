"""Adversarial (F6b1-16, F6b1-18, F6b1-09): LeakIX minimizado, GreyNoise 404 y Tor sin conjunto."""

from datetime import UTC, datetime

import httpx
import pytest
import respx
from infra_adv_support import BAD, attempt, call, dump, jresp, props

from rastro_sdk.datasets import DatasetAccessError, DatasetNotReady, DatasetRecordIn
from rastro_sdk.testing import FakeContext

SECRETS = [
    "CANARY-PASS-hunter2",
    "CANARY-USER-root",
    "CANARY-KEY-AKIA123",
    "CANARY-SAMPLE-dni",
    "CANARY-BODY",
]


def _event(port: str = "9200", leak: bool = True) -> dict:
    ev = {
        "event_type": "leak" if leak else "service",
        "event_source": "ElasticSearchPlugin",
        "ip": "203.0.113.7",
        "host": "203.0.113.7",
        "port": port,
        "protocol": "tcp",
        "transport": ["tcp"],
        "time": "2026-11-02T10:11:12Z",
        "service": {
            "software": {"name": "Elasticsearch", "version": "7.10"},
            "credentials": {
                "username": SECRETS[1],
                "password": SECRETS[0],
                "key": SECRETS[2],
                "noauth": False,
            },
        },
        "http": {
            "url": "http://203.0.113.7:9200/",
            "body": SECRETS[4],
            "header": {"x-key": SECRETS[2]},
        },
    }
    if leak:
        ev["leak"] = {
            "stage": "open",
            "type": "open_database",
            "severity": "high",
            "dataset": {
                "rows": 10,
                "files": 2,
                "size": 99,
                "collections": 1,
                "infected": False,
                "sample": [SECRETS[3], SECRETS[0]],
            },
        }
        ev["summary"] = f"Found {SECRETS[3]} user={SECRETS[1]} pass={SECRETS[0]}"
    return ev


@pytest.fixture
def net():
    with respx.mock(assert_all_called=False) as m:
        yield m


@pytest.mark.parametrize(
    ("tid", "tp", "value"),
    [
        ("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7"),
        ("infra.leakix.domain", "rastro.Domain", "example.com"),
    ],
)
async def test_leakix_no_deja_pasar_credenciales(net, tid, tp, value):
    """F6b1-18: credenciales, muestras y cuerpos de la respuesta no salen en entidades, enlaces,
    propiedades, bitácora ni en lo que el contexto registra."""
    body = {
        "Services": [_event("9200", False), _event("9200", True)],
        "Leaks": [_event("27017", True)],
    }
    net.route().mock(return_value=jresp(body))
    out, ctx = await call(tid, tp, value)
    text = dump(out) + repr(ctx.logs) + repr(ctx.raws) + repr(ctx.progresses)
    for secret in SECRETS:
        assert secret not in text, f"{secret} se coló"


async def test_leakix_leaks_solo_tipo_y_fecha(net):
    """F6b1-18: la propiedad `leaks` lleva solo {type, date} por fuga."""
    body = {"Services": [_event("9200", True)], "Leaks": [_event("27017", True)]}
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7")
    leaks = [x for v in props(out, "leaks") for x in v]
    assert leaks, "debe quedar constancia de las fugas (tipo y fecha)"
    for item in leaks:
        assert set(item) == {"type", "date"}, item
    assert all(str(i["type"]).strip() for i in leaks)
    assert any("2026-11-02" in str(i["date"]) for i in leaks)


async def test_leakix_servicios_como_port(net):
    """F6b1-18: cada servicio sale como rastro.Port, sin duplicar el mismo puerto."""
    body = {"Services": [_event("9200", False), _event("9200", False), _event("22", False)]}
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7")
    ports = [o for o in out if o.type_id == "rastro.Port"]
    assert len(ports) >= 2
    assert len({o.value for o in ports}) == len(ports)


@pytest.mark.parametrize(
    "port", ["abc", "-1", "0", "65536", "99999999999999999999", "", None, 22.5, [22], {"a": 1}]
)
async def test_leakix_puerto_absurdo(net, port):
    """F6b1-18: un puerto inválido no crea un Port con basura ni revienta."""
    ev = _event("22", False)
    ev["port"] = port
    net.route().mock(return_value=jresp({"Services": [ev]}))
    out, exc, _ = await attempt("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7")
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for o in out or []:
        if o.type_id == "rastro.Port":
            assert (
                any(ch.isdigit() for ch in o.value)
                and 0 < int(o.value.split("/")[0].split(":")[-1]) < 65536
            )


async def test_leakix_404_es_sin_datos(net):
    """F6b1-18: un 404 de LeakIX (host desconocido) da 0 resultados, no un error."""
    net.route().mock(return_value=httpx.Response(404, json={"title": "Not Found"}))
    out, exc, _ = await attempt("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7")
    assert exc is None and out == []


async def test_leakix_array_enorme(net):
    """F6b1-18: 10.000 servicios no multiplican la salida."""
    body = {"Services": [_event(str(1 + i % 65000), True) for i in range(10000)]}
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.leakix.host", "rastro.IPv4Address", "203.0.113.7")
    assert len(out) <= 10001
    for secret in SECRETS:
        assert secret not in dump(out)


# --- GreyNoise ---------------------------------------------------------------------------------
async def test_greynoise_404_es_ip_no_vista(net):
    """F6b1-18: 404 de GreyNoise es «no observada»: noise=false, riot=false, sin error ni cuota."""
    body = {
        "ip": "203.0.113.7",
        "noise": False,
        "riot": False,
        "message": "IP not observed scanning the internet or contained in RIOT data set.",
    }
    net.route().mock(return_value=httpx.Response(404, json=body))
    out, exc, _ = await attempt("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7")
    assert exc is None, f"{type(exc).__name__}: {exc}"
    assert props(out, "noise") == [False] and props(out, "riot") == [False]


async def test_greynoise_404_sin_cuerpo_json(net):
    """F6b1-18: un 404 con HTML sigue siendo «no vista»: noise=false, sin error de JSON."""
    net.route().mock(return_value=httpx.Response(404, text="<html>not found</html>"))
    out, exc, _ = await attempt("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7")
    assert exc is None, f"{type(exc).__name__}: {exc}"
    assert props(out, "noise") == [False]


async def test_greynoise_200_completo(net):
    """F6b1-18: suma noise, riot, classification, name y last_seen."""
    body = {
        "ip": "203.0.113.7",
        "noise": True,
        "riot": False,
        "classification": "malicious",
        "name": "Mirai",
        "link": "https://viz.greynoise.io/ip/203.0.113.7",
        "last_seen": "2026-12-20",
        "message": "Success",
    }
    net.route().mock(return_value=jresp(body))
    out, _ = await call("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7")
    for key, want in [
        ("noise", True),
        ("riot", False),
        ("classification", "malicious"),
        ("name", "Mirai"),
        ("last_seen", "2026-12-20"),
    ]:
        assert props(out, key) == [want], key


@pytest.mark.parametrize("noise", ["yes", 1, None, [], "false"])
async def test_greynoise_tipos_cambiados(net, noise):
    """F6b1-18: noise/riot que no son booleanos no se reinterpretan como true («false» es texto)."""
    net.route().mock(
        return_value=jresp(
            {"ip": "203.0.113.7", "noise": noise, "riot": noise, "classification": 5}
        )
    )
    out, exc, _ = await attempt("infra.greynoise.ip", "rastro.IPv4Address", "203.0.113.7")
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    for v in props(out or [], "noise") + props(out or [], "riot"):
        assert isinstance(v, bool) and (v is False or noise is True), (noise, v)


# --- Tor ---------------------------------------------------------------------------------------
def _ctx_tor(ips, **kw) -> FakeContext:
    ctx = FakeContext(limit=100)
    ctx.datasets.load(
        "infra.tor_exits",
        [DatasetRecordIn(key=i, name=i) for i in ips],
        generation_at=kw.get("at", datetime(2026, 12, 20, 8, 0, tzinfo=UTC)),
    )
    return ctx


async def test_tor_sin_conjunto_descargado():
    """F6b1-09/16: sin descargar el conjunto, error que lo dice (nunca tor_exit=false)."""
    _out, exc, _ = await attempt("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.7")
    assert isinstance(exc, DatasetNotReady) or "descargado" in str(exc)


async def test_tor_salida_y_no_salida():
    """F6b1-16: una IPv4 de la lista da tor_exit true; otra, false, las dos con la fecha de la
    lista."""
    ctx = _ctx_tor(["198.51.100.7"])
    yes, _ = await call("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.7", ctx=ctx)
    no, _ = await call("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.8", ctx=ctx)
    assert props(yes, "tor_exit") == [True] and props(no, "tor_exit") == [False]
    assert "2026-12-20" in str(props(yes, "tor_list_at")) and "2026-12-20" in str(
        props(no, "tor_list_at")
    )


@pytest.mark.parametrize("ip", ["2001:db8::1", "::1", "2620:7:6001::ffff:c661:4c07"])
async def test_tor_ipv6_cero_resultados_con_aviso(ip):
    """F6b1-16: una IPv6 da 0 resultados y un aviso."""
    ctx = _ctx_tor(["198.51.100.7"])
    out, ctx = await call("infra.tor.ip_exit", "rastro.IPv6Address", ip, ctx=ctx)
    assert out == []
    assert any(lvl == "warning" for lvl, _ in ctx.logs), ctx.logs


async def test_tor_ipv6_mapeada_nunca_dice_no_salida():
    """F6b1-16: «::ffff:198.51.100.7» es la IPv4 de una salida: o 0 resultados o true, nunca
    false."""
    ctx = _ctx_tor(["198.51.100.7"])
    out, exc, _ = await attempt(
        "infra.tor.ip_exit", "rastro.IPv6Address", "::ffff:198.51.100.7", ctx=ctx
    )
    assert not isinstance(exc, BAD)
    assert False not in props(out or [], "tor_exit")


@pytest.mark.parametrize("ip", ["198.051.100.007", "198.51.100.7 ", "198.51.100.07", "3325256711"])
async def test_tor_formas_raras_de_una_ip_de_salida(ip):
    """F6b1-16: formas raras de la IP de una salida: error o true, nunca «no es salida» en
    silencio."""
    ctx = _ctx_tor(["198.51.100.7"])
    out, exc, _ = await attempt("infra.tor.ip_exit", "rastro.IPv4Address", ip, ctx=ctx)
    assert not isinstance(exc, BAD), f"{type(exc).__name__}: {exc}"
    assert False not in props(out or [], "tor_exit")


async def test_tor_conjunto_viejo_avisa_con_la_fecha():
    """F6b1-09: más de tres intervalos sin actualizar: aviso con la fecha de los datos, y sigue
    respondiendo con los datos que hay."""
    ctx = _ctx_tor(["198.51.100.7"], at=datetime(2026, 11, 3, 8, 0, tzinfo=UTC))
    ctx.datasets.mark_stale("infra.tor_exits")
    out, ctx = await call("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.7", ctx=ctx)
    assert props(out, "tor_exit") == [True]
    warns = [m for lvl, m in ctx.logs if lvl == "warning"]
    assert warns and any("2026" in m and ("11" in m) for m in warns), ctx.logs


async def test_tor_no_lee_otros_conjuntos():
    """F6b1-09: si el transform no tiene declarado el conjunto, leerlo da DatasetAccessError."""
    ctx = _ctx_tor(["198.51.100.7"])
    ctx.datasets.allowed = {"vulns.kev"}
    _, exc, _ = await attempt("infra.tor.ip_exit", "rastro.IPv4Address", "198.51.100.7", ctx=ctx)
    assert isinstance(exc, DatasetAccessError), repr(exc)
