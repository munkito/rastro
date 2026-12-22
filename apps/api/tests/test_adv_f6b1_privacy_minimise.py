"""F6b1-26 (XposedOrNot) y F6b1-18 (LeakIX): minimización. Una respuesta grabada que trae
contraseñas, hashes y muestras de datos no deja nada de eso en entidades, enlaces, procedencia,
auditoría, ejecución ni evidencias exportadas."""

import io
import zipfile
from typing import Any

import httpx
import pytest

from tests.conftest import AuditReader, Client
from tests.f6b1_privacy_support import (
    CONTACT,
    INPUTS,
    SECRET,
    SECRET_HASH,
    dump,
    ok_json,
    run_once,
    set_contact,
)

EMAIL = INPUTS["breaches.xposedornot.email"][1]
XON = "breaches.xposedornot.email"
LEAK_SECRETS = [SECRET, SECRET_HASH, "LEAKIX-ROW-SAMPLE", "admin:hunter2@db"]

# respuesta con la forma de las dos rutas públicas de XposedOrNot, con datos que NO deben quedar
XON_BODY: dict[str, Any] = {
    "email": EMAIL,
    "status": "success",
    "breaches": [["Adobe", "LinkedIn"]],
    "ExposedBreaches": {
        "breaches_details": [
            {
                "breach": "Adobe",
                "details": f"contraseña en claro {SECRET}",
                "domain": "adobe.com",
                "password_risk": "plaintext",
                "xposed_data": "Email addresses;Passwords;Usernames",
                "xposed_date": "2013",
                "xposed_records": 152445165,
                "references": "https://example.invalid/adobe",
                "plaintext_password": SECRET,
                "password_hash": SECRET_HASH,
            },
            {
                "breach": "LinkedIn",
                "details": f"hash {SECRET_HASH}",
                "xposed_data": "Email addresses;Passwords",
                "xposed_date": "2012",
                "xposed_records": 100,
            },
        ]
    },
    "BreachMetrics": {"passwords_strength": [{"PlainText": 1}], "sample": SECRET},
    "PasswordsStrength": [{"PlainText": 1, "sample": SECRET}],
    "plaintext_password": SECRET,
    "password": SECRET,
}


@pytest.fixture(autouse=True)
def _contact(monkeypatch: pytest.MonkeyPatch) -> None:
    set_contact(monkeypatch, CONTACT)


async def evidence_text(admin: Client, gid: str) -> str:
    """Todos los ficheros de una exportación `.rastro` con evidencias, como texto."""
    r = await admin.get(
        f"/api/graphs/{gid}/export", params={"format": "core.rastro", "evidences": 1}
    )
    assert r.status_code == 200, r.text[:300]
    out = []
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        for name in z.namelist():
            out.append(z.read(name).decode("utf-8", "replace"))
    return "\n".join(out)


async def test_xposedornot_keeps_only_name_date_and_classes(admin: Client) -> None:
    """F6b1-26: da `rastro.Breach` con nombre, fecha y clases de datos."""
    _, job, st, seen = await run_once(admin, XON, ok_json(XON_BODY))
    assert job["status"] == "done", job
    breaches = [e for e in st["entities"] if e["type_id"] == "rastro.Breach"]
    assert breaches, "ninguna rastro.Breach en el grafo"
    assert "Adobe" in " ".join(e["value"] for e in breaches)
    assert seen.count >= 1


async def test_xposedornot_secrets_never_stored(admin: Client, audit_log: AuditReader) -> None:
    """F6b1-26: «nunca contraseñas ni datos filtrados» (respuesta grabada que sí los trae)."""
    _, job, st, _ = await run_once(admin, XON, ok_json(XON_BODY))
    assert job["status"] == "done", job
    stored = dump([st["entities"], st["links"], job])
    for secret in (SECRET, SECRET_HASH, "plaintext_password", "password_hash"):
        assert secret not in stored, secret
    audit = dump(await audit_log())
    assert SECRET not in audit and SECRET_HASH not in audit


async def test_xposedornot_evidence_export_has_no_secrets(admin: Client) -> None:
    """F6b1-26: ni siquiera la evidencia exportada conserva contraseñas ni hashes."""
    gid, job, _, _ = await run_once(admin, XON, ok_json(XON_BODY))
    assert job["status"] == "done", job
    text = await evidence_text(admin, gid)
    assert SECRET not in text and SECRET_HASH not in text


async def test_xposedornot_email_not_copied_into_outputs(admin: Client) -> None:
    """Minimización: las `Breach` no repiten el correo consultado (solo lo tiene la entrada)."""
    _, job, st, _ = await run_once(admin, XON, ok_json(XON_BODY))
    assert job["status"] == "done", job
    for e in st["entities"]:
        if e["type_id"] == "rastro.Breach":
            assert EMAIL not in dump(e["properties"]) and EMAIL not in e["value"]


async def test_xposedornot_malformed_names_do_not_break(admin: Client) -> None:
    """Datos malformados: nombres con HTML, nulos o saltos de línea acaban bien o con un error
    claro, nunca con una traza ni con el carácter nulo guardado."""
    body = {**XON_BODY, "breaches": [["<script>x</script>\n\x00Adobe"]]}
    _, job, st, _ = await run_once(admin, XON, ok_json(body))
    assert job["status"] in ("done", "error"), job
    assert "Traceback" not in str(job.get("error"))
    assert "\\u0000" not in dump(st) and "\x00" not in dump(st)


LEAK_HOST: dict[str, Any] = {
    "Services": [
        {
            "ip": "93.184.216.34",
            "port": "5432",
            "protocol": "postgres",
            "host": "db.ejemplo.com",
            "summary": f"dump con {SECRET} y {SECRET_HASH} LEAKIX-ROW-SAMPLE admin:hunter2@db",
            "event_source": "PostgreSQLOpenPlugin",
            "time": "2026-11-01T10:00:00Z",
            "leak": {
                "severity": "high",
                "stage": "open",
                "dataset": {"rows": 10, "size": 99, "sample": "LEAKIX-ROW-SAMPLE"},
            },
            "credentials": {"username": "admin", "password": SECRET},
        }
    ],
    "Leaks": [
        {
            "event_type": "leak",
            "event_source": "MysqlOpenPlugin",
            "time": "2026-10-02T09:00:00Z",
            "ip": "93.184.216.34",
            "port": "3306",
            "summary": f"filas: LEAKIX-ROW-SAMPLE token {SECRET}",
            "leak": {"dataset": {"infected": False, "rows": 3, "sample": SECRET_HASH}},
            "http": {"body": "admin:hunter2@db " + SECRET},
        }
    ],
}


@pytest.mark.parametrize("tid", ["infra.leakix.host", "infra.leakix.domain"])
async def test_leakix_response_with_credentials_is_not_stored(admin: Client, tid: str) -> None:
    """F6b1-18: una respuesta grabada con credenciales o muestras no las deja pasar."""
    _, job, st, seen = await run_once(admin, tid, ok_json(LEAK_HOST))
    assert job["status"] == "done", job
    assert seen.count >= 1
    stored = dump([st["entities"], st["links"], job])
    for secret in LEAK_SECRETS:
        assert secret not in stored, secret
    assert any(e["type_id"] == "rastro.Port" for e in st["entities"]), "sin Port"


async def test_leakix_input_entity_gets_only_type_and_date(admin: Client) -> None:
    """F6b1-18: en la entrada solo `{tipo, fecha}` de cada fuga: no cuelan password,
    credentials, sample, summary ni body."""
    _, job, st, _ = await run_once(admin, "infra.leakix.host", ok_json(LEAK_HOST))
    assert job["status"] == "done", job
    entry = next(e for e in st["entities"] if e["type_id"] == "rastro.IPv4Address")
    text = dump(entry["properties"]).lower()
    for word in ("password", "credentials", "sample", "summary", "hunter2", "body", "dataset"):
        assert word not in text, word


async def test_leakix_evidence_export_has_no_secrets(admin: Client) -> None:
    """F6b1-18: tampoco la evidencia exportada guarda credenciales ni muestras."""
    gid, job, _, _ = await run_once(admin, "infra.leakix.host", ok_json(LEAK_HOST))
    assert job["status"] == "done", job
    text = await evidence_text(admin, gid)
    for secret in LEAK_SECRETS:
        assert secret not in text, secret


async def test_leakix_error_page_does_not_echo_body(admin: Client) -> None:
    """Un 500 con un token en el cuerpo no acaba copiado en el error del job."""
    body = f"fallo interno, token={SECRET}"
    _, job, _, _ = await run_once(
        admin, "infra.leakix.host", lambda _r: httpx.Response(500, text=body)
    )
    assert job["status"] == "error"
    assert SECRET not in dump(job)
