"""`load_machine`: YAML seguro + JSON Schema, con línea, columna y código de cada problema."""

import pytest
from machine_samples import GOOD, minimal

from rastro_sdk.machines.load import load_machine
from rastro_sdk.machines.model import (
    MAX_MACHINE_BYTES,
    BookmarkStep,
    DeleteUnselectedStep,
    FilterStep,
    MachineDef,
    MachineError,
    ParallelStep,
    Problem,
    PromptStep,
    RunStep,
    SelectStep,
    Trigger,
    WaitStep,
)


def problems(text: str | bytes, source: str = "core") -> list[Problem]:
    with pytest.raises(MachineError) as exc:
        load_machine(text, source=source)
    return exc.value.problems


def one(text: str | bytes, source: str = "core") -> Problem:
    found = problems(text, source)
    assert len(found) == 1, found
    return found[0]


def test_carga_una_machine_completa() -> None:
    m = load_machine(GOOD, source="core")
    assert isinstance(m, MachineDef)
    assert m.id == "core.footprint"
    assert m.display_name_en == "Domain footprint"
    assert m.inputs == ("rastro.Domain",)
    assert m.max_entities == 3000
    assert m.steps == (
        RunStep("core.crtsh.domain_to_subdomains", limit=256),
        SelectStep(type="rastro.DNSName"),
        ParallelStep(
            (
                RunStep("core.dns.domain_to_ipv4"),
                RunStep("core.dns.domain_to_mx", settings={"foo": 1}),
            )
        ),
        FilterStep(type="rastro.IPv4Address", where="entity.ip_scope == 'public'"),
        BookmarkStep("blue"),
        PromptStep("¿Seguir?", 3600),
        WaitStep(30),
        DeleteUnselectedStep(),
    )
    assert m.triggers == (Trigger("entity.type == 'rastro.Domain'", "core.dns.domain_to_ipv4", 12),)
    assert m.schedule == "0 7 * * 1"
    assert m.raw["steps"][0]["limit"] == 256
    assert m.where("steps/3/filter/where") == (15, 47)
    assert m.where("steps/3/filter/nada") == (15, 13)  # el antepasado más cercano


def test_valores_por_defecto_y_entrada_en_lista() -> None:
    text = (
        "id: core.x\ndisplay_name: X\ninput: [rastro.IPv4Address, rastro.IPv6Address]\n"
        "steps:\n  - prompt_user: {text: hola}\n"
    )
    m = load_machine(text, source="core")
    assert m.inputs == ("rastro.IPv4Address", "rastro.IPv6Address")
    assert m.max_entities == 5000 and m.steps == (PromptStep("hola", 3600),)
    assert m.description == "" and m.display_name_en is None and m.triggers == ()


def test_acepta_bytes() -> None:
    assert load_machine(minimal().encode(), source="core").id == "core.minima"


def test_machine_propia_sin_id() -> None:
    text = "display_name: X\ninput: rastro.Domain\nsteps:\n  - wait: 5\n"
    assert load_machine(text, source="custom").id == ""


def test_machine_propia_con_id_ajeno() -> None:
    p = one(minimal(), source="custom")
    assert (p.code, p.path, p.line, p.col) == ("id_namespace", "id", 1, 5)


def test_id_de_otro_paquete() -> None:
    p = one(minimal(pkg="acme"), source="core")
    assert (p.code, p.path, p.line) == ("id_namespace", "id", 1)
    assert "core." in p.message


def test_machine_de_paquete_sin_id() -> None:
    p = one("display_name: X\ninput: rastro.Domain\nsteps:\n  - wait: 5\n")
    assert (p.code, p.line, p.col) == ("missing_key", 1, 1)
    assert "«id»" in p.message


def test_demasiado_grande() -> None:
    text = minimal() + "#" * MAX_MACHINE_BYTES
    assert one(text).code == "too_large"


def test_no_utf8_y_nulo() -> None:
    assert one(b"id: \xff\n").code == "encoding"
    assert one("id: a\x00\n").code == "encoding"


def test_alias() -> None:
    text = minimal() + "triggers:\n  - &t {when: 'true', run: a.b.c}\n  - *t\n"
    p = one(text)
    assert (p.code, p.line) == ("yaml_alias", 8)


def test_anidamiento() -> None:
    assert one("a: " + "[" * 100 + "]" * 100 + "\n").code == "yaml_depth"


def test_clave_repetida() -> None:
    p = one(minimal() + "display_name: Y\n")
    assert (p.code, p.line, p.col) == ("duplicate_key", 6, 1)


def test_raiz_que_no_es_mapa() -> None:
    p = one("- a\n- b\n")
    assert (p.code, p.line, p.col, p.path) == ("wrong_type", 1, 1, "")


def test_documento_vacio() -> None:
    assert one("").code == "wrong_type"


def test_clave_desconocida_arriba_con_su_posicion() -> None:
    p = one(minimal() + "evil: true\n")
    assert (p.code, p.path, p.line, p.col) == ("unknown_key", "evil", 6, 1)
    assert "«evil»" in p.message


def test_clave_desconocida_en_un_paso() -> None:
    text = minimal() + "    limt: 12\n"
    p = one(text)
    assert (p.code, p.path, p.line, p.col) == ("unknown_key", "steps/0/limt", 6, 5)


def test_paso_con_dos_tipos_da_un_solo_problema() -> None:
    text = minimal() + "    wait: 5\n"
    p = one(text)
    assert (p.code, p.path, p.line, p.col) == ("invalid_step", "steps/0", 5, 5)
    assert "run" in p.message and "wait" in p.message


def test_paso_sin_tipo() -> None:
    text = "id: core.x\ndisplay_name: X\ninput: rastro.Domain\nsteps:\n  - {foo: 1}\n"
    assert one(text).code == "invalid_step"


@pytest.mark.parametrize(
    ("step", "code", "path"),
    [
        ("  - run: core.dns.a\n    limit: 13\n", "limit_invalid", "steps/1/limit"),
        ("  - bookmark: pink\n", "bookmark_color", "steps/1/bookmark"),
        ("  - select: {bookmark: pink}\n", "bookmark_color", "steps/1/select/bookmark"),
        ("  - wait: 301\n", "wait_too_long", "steps/1/wait"),
        ("  - wait: 0\n", "out_of_range", "steps/1/wait"),
        ("  - wait: '5'\n", "wrong_type", "steps/1/wait"),
        ("  - wait: 5.5\n", "wrong_type", "steps/1/wait"),
        ("  - prompt_user: {text: a, timeout: 59}\n", "prompt_timeout_range",
         "steps/1/prompt_user/timeout"),
        ("  - prompt_user: {text: a, timeout: 86401}\n", "prompt_timeout_range",
         "steps/1/prompt_user/timeout"),
        ("  - prompt_user: {timeout: 60}\n", "missing_key", "steps/1/prompt_user"),
        ("  - prompt_user: ''\n", "too_short", "steps/1/prompt_user"),
        ("  - delete_unselected: false\n", "invalid_value", "steps/1/delete_unselected"),
        ("  - filter: {}\n", "too_short", "steps/1/filter"),
        ("  - filter: {type: 'no es un tipo'}\n", "invalid_value", "steps/1/filter/type"),
        ("  - filter: {where: ''}\n", "too_short", "steps/1/filter/where"),
        ("  - run: 'Core.DNS'\n", "invalid_value", "steps/1/run"),
        ("  - parallel: []\n", "too_short", "steps/1/parallel"),
        ("  - parallel:\n      - parallel: [{run: a.b.c}]\n        run: a.b.c\n", "nested_parallel",
         "steps/1/parallel/0/parallel"),
        ("  - parallel:\n      - filter: {type: rastro.Domain}\n", "unknown_key",
         "steps/1/parallel/0/filter"),
    ],
)  # fmt: skip
def test_cada_codigo_de_forma(step: str, code: str, path: str) -> None:
    found = problems(minimal() + step)
    assert code in [p.code for p in found], found
    p = next(p for p in found if p.code == code)
    assert p.path == path
    assert p.line >= 6 and p.col >= 1


def test_demasiadas_ramas() -> None:
    branches = "".join("      - run: core.dns.a\n" for _ in range(9))
    p = one(minimal() + "  - parallel:\n" + branches)
    assert (p.code, p.path, p.line) == ("too_many_branches", "steps/1/parallel", 7)


def test_max_entities_fuera_de_rango() -> None:
    p = one(minimal() + "max_entities: 10001\n")
    assert (p.code, p.line, p.col) == ("max_entities_range", 6, 15)


def test_tipos_cruzados() -> None:
    assert one("id: core.x\ndisplay_name: X\ninput: rastro.Domain\nsteps: {run: a.b.c}\n").code == (
        "wrong_type"
    )
    assert one(minimal() + "triggers: {when: a}\n").code == "wrong_type"
    assert "lista" in one(minimal() + "triggers: 3\n").message


def test_entrada_repetida_o_vacia() -> None:
    base = "id: core.x\ndisplay_name: X\nsteps:\n  - wait: 1\n"
    assert one(base + "input: []\n").code == "too_short"
    assert one(base + "input: [rastro.Domain, rastro.Domain]\n").code == "invalid_value"


def test_varios_problemas_ordenados_por_linea() -> None:
    text = "id: core.x\nzz: 1\ndisplay_name: ''\ninput: rastro.Domain\nsteps:\n  - wait: 999\n"
    found = problems(text)
    assert [p.code for p in found] == ["unknown_key", "too_short", "wait_too_long"]
    assert [p.line for p in found] == [2, 3, 6]
    assert all(set(p.to_dict()) == {"path", "line", "col", "code", "message"} for p in found)


def test_settings_con_valores_hostiles() -> None:
    assert one(minimal() + "    settings: {a: [1, 2]}\n").code == "wrong_type"
    assert one(minimal() + "    settings: {a: null}\n").code == "wrong_type"


def test_numeros_no_finitos() -> None:
    p = one(minimal() + "    settings: {a: .nan}\n")
    assert (p.code, p.path) == ("invalid_value", "steps/0/settings/a")


@pytest.mark.parametrize("tag", ["!!binary aGk=", "!!set {a, b}", "2026-01-01"])
def test_valores_que_no_son_json(tag: str) -> None:
    assert one(minimal().replace("Mínima", tag)).code == "wrong_type"
