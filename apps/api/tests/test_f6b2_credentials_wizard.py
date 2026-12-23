"""F6b-2 (D4, F6b2-09): asistente de credenciales en la terminal. Sin BD ni red: la entrada, la
comprobación y el guardado se inyectan."""

from typing import Any

import pytest

from rastro_api import credentials_wizard as wiz

ABUSE: dict[str, Any] = {
    "id": "abusech",
    "auth": "api_key",
    "license": "No comercial",
    "quota": "Sin cifras",
    "key_url": "https://auth.abuse.ch/",
    "key_check": {"url": "https://mb-api.abuse.ch/api/v1/", "auth": {"in": "header", "name": "K"}},
}
NOCHECK: dict[str, Any] = {"id": "nocheck", "auth": "api_key", "docs_url": "https://x.example/"}
SOURCES = [("threatintel", ABUSE), ("demo", NOCHECK)]
SECRET = "test-key-wizard-123"


class Fake:
    def __init__(self, answers: list[str], result: str = "valid") -> None:
        self.answers = answers
        self.result = result
        self.stored: list[tuple[str, str]] = []
        self.out: list[str] = []
        self.checked: list[str] = []

    def ask(self, prompt: str) -> str:
        self.out.append(prompt)
        return self.answers.pop(0)

    def secret(self, prompt: str) -> str:
        return SECRET

    async def check(self, raw: dict[str, Any], secret: str) -> str:
        self.checked.append(secret)
        return self.result

    async def store(self, source: str, secret: str, result: str | None) -> None:
        self.stored.append((source, secret))

    def say(self, text: str) -> None:
        self.out.append(text)

    def io(self) -> wiz.WizardIO:
        return wiz.WizardIO(
            ask=self.ask, secret=self.secret, check=self.check, store=self.store, say=self.say
        )


async def test_clave_valida_se_guarda() -> None:
    f = Fake([])
    assert await wiz.run(SOURCES, "abusech", f.io(), configured=set()) == 0
    assert f.stored == [("abusech", SECRET)] and f.checked == [SECRET]
    text = "\n".join(f.out)
    assert "https://auth.abuse.ch/" in text and "No comercial" in text
    assert SECRET not in text


async def test_clave_rechazada_no_se_guarda() -> None:
    f = Fake([], result="rejected")
    assert await wiz.run(SOURCES, "abusech", f.io(), configured=set()) == 1
    assert f.stored == []
    assert SECRET not in "\n".join(f.out)


@pytest.mark.parametrize(("answer", "saved"), [("s", True), ("n", False), ("", False)])
async def test_resultado_dudoso_pregunta(answer: str, saved: bool) -> None:
    f = Fake([answer], result="unreachable")
    await wiz.run(SOURCES, "abusech", f.io(), configured=set())
    assert bool(f.stored) is saved


async def test_sin_key_check_pregunta_antes_de_guardar() -> None:
    f = Fake(["s"])
    await wiz.run(SOURCES, "nocheck", f.io(), configured=set())
    assert f.checked == [] and f.stored == [("nocheck", SECRET)]
    assert "https://x.example/" in "\n".join(f.out)


async def test_sin_fuente_elige_de_la_lista() -> None:
    f = Fake(["1"])
    await wiz.run(SOURCES, None, f.io(), configured={"nocheck"})
    listing = "\n".join(f.out)
    assert "abusech" in listing and "nocheck" in listing and "configurada" in listing
    assert f.stored == [("abusech", SECRET)]


@pytest.mark.parametrize("answer", ["0", "9", "x", ""])
async def test_eleccion_invalida_no_hace_nada(answer: str) -> None:
    f = Fake([answer])
    assert await wiz.run(SOURCES, None, f.io(), configured=set()) == 1
    assert f.stored == [] and f.checked == []


async def test_fuente_desconocida() -> None:
    f = Fake([])
    assert await wiz.run(SOURCES, "nope", f.io(), configured=set()) == 1


def test_url_de_la_clave() -> None:
    assert wiz.key_url(SOURCES, "abusech") == "https://auth.abuse.ch/"
    assert wiz.key_url(SOURCES, "nocheck") == "https://x.example/"
    assert wiz.key_url(SOURCES, "nope") is None
