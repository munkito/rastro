"""Adversariales de `rastro-sdk package build|sign|pubkey` (F6-28), desde docs/desarrollo-transforms.md."""

import base64
import hashlib
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/></svg>'
ALLOWED_PREFIXES = ("package.yaml", "entities/", "icons/", "README.md", "LICENSE")


def run(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    code = "import sys; from rastro_sdk.cli import main; sys.exit(main())"
    return subprocess.run(
        [sys.executable, "-I", "-c", code, "package", *args],
        capture_output=True, text=True, cwd=cwd, timeout=60, env={**os.environ, "PYTHONPATH": ""},
    )  # fmt: skip


def entity(pkg: str) -> dict[str, object]:
    return {
        "id": f"{pkg}.Widget", "display_name": "Widget", "display_name_en": "Widget",
        "category": "device", "base": "rastro.Unknown", "icon": "icons/widget.svg",
        "value_property": "name", "display_property": "name", "normalizer": "lower",
        "properties": [{"name": "name", "type": "string", "required": True, "matching": "strict"}],
        "sample_value": "w-1",
    }  # fmt: skip


def make_pkg(root: Path, pkg: str = "acme", **man: Any) -> Path:
    d = root / pkg
    (d / "entities").mkdir(parents=True)
    (d / "icons").mkdir()
    manifest = {
        "id": pkg,
        "version": "1.0.0",
        "contract": 1,
        "name": "N",
        "author": "A",
        "license": "MIT",
    }
    manifest.update(man)
    (d / "package.yaml").write_text(yaml.safe_dump(manifest))
    (d / "entities" / "main.yaml").write_text(yaml.safe_dump([entity(pkg)]))
    (d / "icons" / "widget.svg").write_text(SVG)
    return d


def names(z: Path) -> list[str]:
    with zipfile.ZipFile(z) as f:
        return f.namelist()


@pytest.fixture
def key(tmp_path: Path) -> tuple[Path, Ed25519PrivateKey]:
    k = Ed25519PrivateKey.generate()
    p = tmp_path / "clave.pem"
    p.write_bytes(k.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    return p, k


def pub_b64(k: Ed25519PrivateKey) -> str:
    return base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


# ---------- build ----------


def test_build_nombre_por_defecto_y_solo_ficheros_permitidos(tmp_path: Path) -> None:
    d = make_pkg(tmp_path)
    (d / "README.md").write_text("hola")
    (d / "LICENSE").write_text("MIT")
    for extra in ("mal.py", ".env", "notas.txt", "icons/x.png", "run.sh"):
        (d / extra).write_text("x")
    (d / "tests").mkdir()
    (d / "tests" / "test_x.py").write_text("assert True")
    (d / "__pycache__").mkdir()
    (d / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (d / ".git").mkdir()
    (d / ".git" / "config").write_text("[core]")
    r = run("build", str(d), cwd=tmp_path)
    assert r.returncode == 0, r.stderr + r.stdout
    out = tmp_path / "acme-1.0.0.zip"
    assert out.exists()
    got = names(out)
    assert "package.yaml" in got and all(n.startswith(ALLOWED_PREFIXES) for n in got), got
    assert not any(
        n.endswith((".py", ".pyc", ".sh", ".png", ".txt")) or ".git" in n or ".env" in n
        for n in got
    )
    assert any(w in (r.stdout + r.stderr) for w in ("mal.py", "tests", "run.sh")), (
        "debe avisar de lo que deja fuera"
    )
    assert "Traceback" not in r.stderr


def test_build_con_salida_propia_y_nombres_limpios(tmp_path: Path) -> None:
    d = make_pkg(tmp_path)
    out = tmp_path / "otro" / "x.zip"
    out.parent.mkdir()
    r = run("build", str(d), "-o", str(out))
    assert r.returncode == 0, r.stderr
    for n in names(out):
        assert not n.startswith(("/", "./", "../")) and "\\" not in n and "\x00" not in n
    with zipfile.ZipFile(out) as z:
        assert z.testzip() is None
        assert not any(i.external_attr >> 28 == 0xA for i in z.infolist()), "sin enlaces simbólicos"


def test_build_no_empaqueta_un_enlace_a_fuera(tmp_path: Path) -> None:
    d = make_pkg(tmp_path)
    secret = tmp_path / "secreto.txt"
    secret.write_text("CONTENIDO-SECRETO-XYZ")
    (d / "README.md").symlink_to(secret)
    (d / "icons" / "fuga.svg").symlink_to(secret)
    r = run("build", str(d), "-o", str(tmp_path / "o.zip"))
    out = tmp_path / "o.zip"
    if out.exists():
        with zipfile.ZipFile(out) as z:
            assert all(b"CONTENIDO-SECRETO-XYZ" not in z.read(n) for n in z.namelist())
    else:
        assert r.returncode != 0
    assert "Traceback" not in r.stderr


@pytest.mark.parametrize(
    "bad",
    [
        {"transforms": [{"id": "x"}]},
        {"formats": [{"id": "x"}]},
        {"reports": [{"id": "x"}]},
    ],
)
def test_build_falla_si_el_manifiesto_declara_codigo(tmp_path: Path, bad: dict[str, Any]) -> None:
    d = make_pkg(tmp_path, **bad)
    r = run("build", str(d), "-o", str(tmp_path / "o.zip"))
    assert r.returncode != 0 and not (tmp_path / "o.zip").exists()
    assert "Traceback" not in r.stderr


def test_build_falla_con_tipo_fuera_del_espacio_de_nombres(tmp_path: Path) -> None:
    d = make_pkg(tmp_path)
    ent = entity("acme") | {"id": "rastro.Intruso"}
    (d / "entities" / "main.yaml").write_text(yaml.safe_dump([ent]))
    r = run("build", str(d), "-o", str(tmp_path / "o.zip"))
    assert r.returncode != 0 and not (tmp_path / "o.zip").exists()


@pytest.mark.parametrize(
    "svg",
    ['<svg xmlns="http://www.w3.org/2000/svg"><script>1</script></svg>',
     '<svg xmlns="http://www.w3.org/2000/svg" onload="x()"/>',
     '<svg xmlns="http://www.w3.org/2000/svg"><circle fill="url(http://e.example/x)"/></svg>',
     '<!DOCTYPE svg [<!ENTITY a "b">]><svg xmlns="http://www.w3.org/2000/svg">&a;</svg>'],
)  # fmt: skip
def test_build_falla_con_svg_hostil(tmp_path: Path, svg: str) -> None:
    d = make_pkg(tmp_path)
    (d / "icons" / "widget.svg").write_text(svg)
    r = run("build", str(d), "-o", str(tmp_path / "o.zip"))
    assert r.returncode != 0 and not (tmp_path / "o.zip").exists()
    assert "Traceback" not in r.stderr


def test_build_yaml_con_alias_o_etiquetas_falla(tmp_path: Path) -> None:
    for i, text in enumerate(("a: &x 1\nb: *x\n", "a: !!python/object/apply:os.system ['id']\n")):
        d = make_pkg(tmp_path / f"c{i}", "acme")
        (d / "entities" / "malo.yaml").write_text(text)
        r = run("build", str(d), "-o", str(d.parent / "o.zip"))
        assert r.returncode != 0 and "Traceback" not in r.stderr


@pytest.mark.parametrize("where", ["nada", "sin_manifiesto", "manifiesto_roto"])
def test_build_entradas_rotas(tmp_path: Path, where: str) -> None:
    if where == "nada":
        target = tmp_path / "no_existe"
    else:
        target = tmp_path / "p"
        target.mkdir()
        if where == "manifiesto_roto":
            (target / "package.yaml").write_text("id: [\n")
    r = run("build", str(target), "-o", str(tmp_path / "o.zip"))
    assert r.returncode != 0 and not (tmp_path / "o.zip").exists()
    assert "Traceback" not in r.stderr and (r.stderr or r.stdout)


def test_build_id_o_version_con_trucos_no_escapa_de_la_carpeta(tmp_path: Path) -> None:
    d = make_pkg(tmp_path, version="1.0.0")
    (d / "package.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "../fuera",
                "version": "1.0.0",
                "contract": 1,
                "name": "N",
                "author": "A",
                "license": "MIT",
            }
        )
    )
    work = tmp_path / "trabajo"
    work.mkdir()
    r = run("build", str(d), cwd=work)
    assert r.returncode != 0
    assert (
        not list(tmp_path.glob("*.zip"))
        and not list(work.glob("**/*.zip"))
        and not (tmp_path.parent / "fuera-1.0.0.zip").exists()
    )


def test_build_no_incluye_ficheros_fuera_de_las_carpetas_conocidas(tmp_path: Path) -> None:
    d = make_pkg(tmp_path)
    (d / "entities" / "sub").mkdir()
    (d / "entities" / "sub" / "hondo.yaml").write_text("[]\n")
    (d / "otra").mkdir()
    (d / "otra" / "x.yaml").write_text("[]\n")
    r = run("build", str(d), "-o", str(tmp_path / "o.zip"))
    if r.returncode == 0:
        got = names(tmp_path / "o.zip")
        assert "otra/x.yaml" not in got


# ---------- sign / pubkey ----------


def built(tmp_path: Path) -> Path:
    d = make_pkg(tmp_path)
    out = tmp_path / "p.zip"
    assert run("build", str(d), "-o", str(out)).returncode == 0
    return out


def test_firma_verifica_con_la_clave_publica(
    tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]
) -> None:
    pem, k = key
    z = built(tmp_path)
    r = run("sign", str(z), "--key", str(pem))
    assert r.returncode == 0, r.stderr
    sig = Path(f"{z}.sig")
    assert sig.exists()
    raw = base64.b64decode(sig.read_bytes().strip(), validate=False)
    assert len(raw) == 64
    k.public_key().verify(raw, hashlib.sha256(z.read_bytes()).digest())
    assert run("sign", str(z), "--key", str(pem), "-o", str(tmp_path / "otra.sig")).returncode == 0
    assert (tmp_path / "otra.sig").read_bytes() == sig.read_bytes(), "Ed25519 es determinista"


def test_firma_cambia_si_cambia_el_zip(tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]) -> None:
    pem, k = key
    z = built(tmp_path)
    run("sign", str(z), "--key", str(pem))
    first = Path(f"{z}.sig").read_bytes()
    z.write_bytes(z.read_bytes() + b"\x00")
    run("sign", str(z), "--key", str(pem))
    assert Path(f"{z}.sig").read_bytes() != first


def test_pubkey_da_32_bytes_en_base64_y_no_filtra_la_privada(
    tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]
) -> None:
    pem, k = key
    r = run("pubkey", "--key", str(pem))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == pub_b64(k)
    priv = base64.b64encode(
        k.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    ).decode()
    assert priv not in r.stdout + r.stderr and "PRIVATE" not in r.stdout + r.stderr


def test_clave_como_semilla_base64_da_la_misma_publica(
    tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]
) -> None:
    pem, k = key
    seed = base64.b64encode(
        k.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    ).decode()
    f = tmp_path / "semilla.key"
    f.write_text(seed + "\n")
    r = run("pubkey", "--key", str(f))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == pub_b64(k)
    z = built(tmp_path)
    assert run("sign", str(z), "--key", str(f)).returncode == 0
    k.public_key().verify(
        base64.b64decode(Path(f"{z}.sig").read_bytes().strip()),
        hashlib.sha256(z.read_bytes()).digest(),
    )


@pytest.mark.parametrize("content", [b"", b"basura", b"A" * 10, base64.b64encode(b"x" * 31), base64.b64encode(b"x" * 33),
                                     b"-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n", b"\xff\xfe\x00"])  # fmt: skip
def test_clave_invalida_falla_limpio_y_no_escribe_firma(tmp_path: Path, content: bytes) -> None:
    f = tmp_path / "mala.key"
    f.write_bytes(content)
    z = built(tmp_path)
    for args in (("sign", str(z), "--key", str(f)), ("pubkey", "--key", str(f))):
        r = run(*args)
        assert r.returncode != 0 and "Traceback" not in r.stderr, (content[:10], args[0])
    assert not Path(f"{z}.sig").exists()


def test_sign_y_pubkey_sin_clave_o_con_zip_inexistente(
    tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]
) -> None:
    pem, _ = key
    assert run("sign", str(tmp_path / "nada.zip"), "--key", str(pem)).returncode != 0
    assert run("sign", str(built(tmp_path))).returncode != 0
    assert run("pubkey", "--key", str(tmp_path / "no_existe.pem")).returncode != 0
    assert not list(tmp_path.glob("nada.zip*"))


def test_firmar_un_zip_vacio_o_un_directorio(
    tmp_path: Path, key: tuple[Path, Ed25519PrivateKey]
) -> None:
    pem, _ = key
    empty = tmp_path / "vacio.zip"
    empty.write_bytes(b"")
    r = run("sign", str(empty), "--key", str(pem))
    assert "Traceback" not in r.stderr
    r = run("sign", str(tmp_path), "--key", str(pem))
    assert r.returncode != 0
