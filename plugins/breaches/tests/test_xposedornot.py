"""XposedOrNot: minimización, 404, cuota diaria y de la fuente, privacidad del correo."""

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import respx
from breaches_tests_helpers import CHECK, EMAIL, run, spec

from rastro_sdk.errors import QuotaExhausted

URL = f"{CHECK}ana.ruiz%40ejemplo.example"
SECRET = "hunter2-contraseña-filtrada"
LEAKY = {
    "status": "success",
    "email": EMAIL,
    "password": SECRET,
    "breaches": [
        [
            {
                "breach": "Adobe",
                "xposed_date": "2013-10-04",
                "xposed_data": "Email addresses;Password hints;Passwords",
                "xposed_records": 152445165,
                "password_risk": "plaintext",
                "domain": "adobe.com",
                "details": f"contraseña {SECRET}",
                "logo": "https://x/y.png",
            },
            {
                "breach": "Canva",
                "xposed_date": "2019",
                "xposed_data": ["Emails", "Names", "Emails"],
            },
            {"breach": "adobe"},
            {"nombre": "sin clave"},
            7,
        ]
    ],
}


def test_spec() -> None:
    s = spec()
    assert s.personal_data is True and s.active is False and s.source_id == "xposedornot"
    assert s.inputs == ("rastro.EmailAddress",) and s.outputs == ("rastro.Breach",)
    assert "XposedOrNot" in (s.disclaimer or "")


@respx.mock
async def test_only_name_date_and_data_classes_come_out() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=LEAKY))
    out, ctx = await run()
    assert [(o.type_id, o.value, o.link_label) for o in out] == [
        ("rastro.Breach", "Adobe", "expuesto en"),
        ("rastro.Breach", "Canva", "expuesto en"),
    ]
    assert out[0].properties == {
        "name": "Adobe",
        "breach_date": "2013-10-04",
        "breach_year": "2013",
        "data_classes": ["Email addresses", "Password hints", "Passwords"],
    }
    assert out[1].properties == {
        "name": "Canva",
        "breach_year": "2019",
        "data_classes": ["Emails", "Names"],
    }
    everything = json.dumps([o.properties for o in out]) + repr(ctx.logs) + repr(ctx.raws)
    for leaked in (SECRET, "152445165", "adobe.com", "plaintext", EMAIL, "ana.ruiz"):
        assert leaked not in everything


@respx.mock
async def test_names_only_response_shape() -> None:
    respx.get(URL).mock(
        return_value=httpx.Response(200, json={"breaches": [["Tesco", "KiwiFarms", "Tesco"]]})
    )
    out, _ = await run()
    assert [o.value for o in out] == ["Tesco", "KiwiFarms"]
    assert out[0].properties == {"name": "Tesco"}


@respx.mock
async def test_provenance_url_and_hash_do_not_carry_the_email() -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=LEAKY))
    _, ctx = await run()
    assert ctx.raws and all("ejemplo" not in url and "ruiz" not in url for _, url in ctx.raws)
    assert ctx.raws[0][1].endswith("{correo}")


@respx.mock
async def test_not_found_is_empty_without_logging_the_email() -> None:
    respx.get(URL).mock(return_value=httpx.Response(404, json={"Error": "Not found"}))
    out, ctx = await run()
    assert out == [] and EMAIL not in repr(ctx.logs)


@respx.mock
async def test_limit_is_respected() -> None:
    names = [[f"B{i}" for i in range(30)]]
    respx.get(URL).mock(return_value=httpx.Response(200, json={"breaches": names}))
    out, _ = await run(limit=5)
    assert [o.value for o in out] == [f"B{i}" for i in range(5)]


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "sin-arroba",
        "a@b",
        "a b@c.example",
        "a@@c.example",
        "a/b@c.example",
        "x" * 300 + "@a.es",
    ],
)
@respx.mock
async def test_invalid_email_fails_without_request(bad: str) -> None:
    with pytest.raises(Exception, match="correo válida"):
        await run(bad)
    assert respx.calls.call_count == 0


@respx.mock
async def test_email_is_percent_encoded_in_the_path() -> None:
    route = respx.get(f"{CHECK}a%2Bb%40ejemplo.example").mock(return_value=httpx.Response(404))
    await run("a+b@ejemplo.example")
    assert route.called


@respx.mock
async def test_the_101st_query_of_the_day_is_source_quota(fresh_quota: Any) -> None:
    respx.get(URL).mock(return_value=httpx.Response(404))
    for _ in range(100):
        await run()
    with pytest.raises(QuotaExhausted) as err:
        await run()
    assert err.value.source == "breaches.xposedornot"
    assert err.value.retry_after == 2 * 3600  # hasta las 00:00 UTC desde las 22:00
    assert respx.calls.call_count == 100  # la 101.ª no salió
    fresh_quota["now"] = datetime(2026, 12, 23, 0, 0, 1, tzinfo=UTC)  # día nuevo
    await run()
    assert respx.calls.call_count == 101


@respx.mock
async def test_429_from_the_source_is_source_quota() -> None:
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"Retry-After": "3600"}))
    with pytest.raises(QuotaExhausted) as err:
        await run()
    assert err.value.retry_after == 3600
    respx.get(URL).mock(return_value=httpx.Response(429))
    with pytest.raises(QuotaExhausted) as err:
        await run()
    assert err.value.retry_after is None


@respx.mock
async def test_errors_never_include_the_email() -> None:
    respx.get(URL).mock(return_value=httpx.Response(500))
    with pytest.raises(Exception, match="respondió 500") as err:
        await run()
    assert EMAIL not in str(err.value)
    respx.get(URL).mock(side_effect=httpx.ConnectError("boom " + EMAIL))
    with pytest.raises(Exception, match="no responde") as err:
        await run()
    assert EMAIL not in str(err.value)
    respx.get(URL).mock(return_value=httpx.Response(200, text="no json"))
    with pytest.raises(Exception, match="JSON"):
        await run()


@respx.mock
@pytest.mark.parametrize("body", [[], "x", {"breaches": "x"}, {"breaches": [None, [None]]}])
async def test_unexpected_shapes_give_no_results(body: Any) -> None:
    respx.get(URL).mock(return_value=httpx.Response(200, json=body))
    out, _ = await run()
    assert out == []


@pytest.mark.parametrize("raw", ["nan", "inf", "-inf", "1e309"])
@respx.mock
async def test_non_finite_retry_after_is_ignored(raw: str) -> None:
    respx.get(URL).mock(return_value=httpx.Response(429, headers={"Retry-After": raw}))
    with pytest.raises(QuotaExhausted) as err:
        await run()
    assert err.value.retry_after is None
