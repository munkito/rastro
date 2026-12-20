"""Firma Ed25519 de paquetes y `rastro-sdk package build|sign|pubkey` (F6 · E5)."""

import base64
from pathlib import Path

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from package_samples import files

from rastro_sdk import package_sign as ps
from rastro_sdk.cli import main
from rastro_sdk.package_archive import read_package


def write_dir(root: Path, content: dict[str, bytes]) -> Path:
    for name, body in content.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body)
    return root


def pem_key(tmp_path: Path) -> tuple[Path, Ed25519PrivateKey]:
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    path = tmp_path / "clave.pem"
    path.write_bytes(pem)
    return path, key


def test_firma_valida_da_la_huella() -> None:
    key = Ed25519PrivateKey.generate()
    sig = ps.sign(b"zip", key)
    assert ps.verify(b"zip", sig, [key.public_key()]) == ps.fingerprint(key.public_key())


def test_firma_en_bruto_tambien_vale() -> None:
    key = Ed25519PrivateKey.generate()
    raw = base64.b64decode(ps.sign(b"zip", key))
    assert len(raw) == 64
    assert ps.verify(b"zip", raw, [key.public_key()]) is not None


def test_firma_de_otro_contenido_no_vale() -> None:
    key = Ed25519PrivateKey.generate()
    assert ps.verify(b"otro", ps.sign(b"zip", key), [key.public_key()]) is None


def test_firma_de_otra_clave_no_vale() -> None:
    key, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    assert ps.verify(b"zip", ps.sign(b"zip", key), [other.public_key()]) is None


@pytest.mark.parametrize("bad", [b"", b"no-es-base64!!", base64.b64encode(b"x" * 10), b"A" * 5000])
def test_firma_mal_formada(bad: bytes) -> None:
    with pytest.raises(ps.SignatureFormatError):
        ps.parse_signature(bad)


@pytest.mark.parametrize("bad", ["", "%%%", base64.b64encode(b"x" * 31).decode()])
def test_clave_publica_mal_formada(bad: str) -> None:
    with pytest.raises(ps.SignatureFormatError):
        ps.parse_public_key(bad)


def test_clave_publica_ida_y_vuelta() -> None:
    pub = Ed25519PrivateKey.generate().public_key()
    again = ps.parse_public_key(ps.public_text(pub))
    assert ps.fingerprint(again) == ps.fingerprint(pub)
    assert ps.fingerprint(pub).startswith("ed25519:") and len(ps.fingerprint(pub)) == 24


def test_semilla_base64_como_clave_privada(tmp_path: Path) -> None:
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    path = tmp_path / "semilla.txt"
    path.write_bytes(base64.b64encode(seed))
    assert ps.fingerprint(ps.load_private_key(path).public_key()) == ps.fingerprint(
        key.public_key()
    )


def test_build_empaqueta_solo_lo_permitido(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = write_dir(tmp_path / "acme", {**files(), "tests/test_a.py": b"x", "notas.txt": b"x"})
    out = tmp_path / "acme.zip"
    assert main(["package", "build", str(src), "-o", str(out)]) == 0
    pkg = read_package(out.read_bytes())
    assert set(pkg.files) == {"package.yaml", "entities/acme.yaml", "icons/widget.svg"}
    assert "notas.txt" in capsys.readouterr().err


def test_build_rechaza_manifiesto_con_codigo(tmp_path: Path) -> None:
    manifest = {**yaml.safe_load(files()["package.yaml"]), "transforms": ["transforms/a.py"]}
    src = write_dir(
        tmp_path / "acme", {**files(), "package.yaml": yaml.safe_dump(manifest).encode()}
    )
    assert main(["package", "build", str(src), "-o", str(tmp_path / "a.zip")]) == 1


def test_build_rechaza_regex_que_re2_no_admite(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    types = yaml.safe_load(files()["entities/acme.yaml"])
    types[0]["regex_detect"] = r"^(W)\1$"
    content = {**files(), "entities/acme.yaml": yaml.safe_dump(types).encode()}
    src = write_dir(tmp_path / "acme", content)
    assert main(["package", "build", str(src), "-o", str(tmp_path / "a.zip")]) == 1
    assert "type_regex_unsupported: acme.Widget.regex_detect" in capsys.readouterr().err
    assert not (tmp_path / "a.zip").exists()


def test_sign_y_pubkey(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    key_path, key = pem_key(tmp_path)
    zip_path = tmp_path / "acme.zip"
    zip_path.write_bytes(b"contenido")
    assert main(["package", "sign", str(zip_path), "--key", str(key_path)]) == 0
    sig = (tmp_path / "acme.zip.sig").read_bytes()
    assert ps.verify(b"contenido", sig, [key.public_key()]) is not None
    capsys.readouterr()
    assert main(["package", "pubkey", "--key", str(key_path)]) == 0
    assert capsys.readouterr().out.strip() == ps.public_text(key.public_key())


def test_sign_con_clave_ilegible(tmp_path: Path) -> None:
    bad = tmp_path / "mala.pem"
    bad.write_text("-----BEGIN PRIVATE KEY-----\nAAAA\n-----END PRIVATE KEY-----\n")
    (tmp_path / "a.zip").write_bytes(b"x")
    assert main(["package", "sign", str(tmp_path / "a.zip"), "--key", str(bad)]) == 1
