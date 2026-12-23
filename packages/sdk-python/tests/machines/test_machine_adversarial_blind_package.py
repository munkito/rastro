"""Adversariales a ciegas: machines dentro de paquetes instalables (`read_package`)."""

from __future__ import annotations

import io
import stat
import sys
import time
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from package_samples import files, raw_zip, with_info

from rastro_sdk.package_archive import PackageError, PackageMachineError, read_package

M = "id: acme.m1\ndisplay_name: P\ninput: acme.Widget\nsteps:\n  - run: acme.x.y\n"


def pkg(extra: dict[str, bytes]) -> bytes:
    return raw_zip({**files(), **extra})


def test_valid_machine_accepted() -> None:
    a = read_package(pkg({"machines/m1.yaml": M.encode()}))
    assert a is not None


@pytest.mark.parametrize(
    "name",
    ["machines/a-b_c.yaml", "machines/0a.yaml", "machines/a" + "b" * 100 + ".yaml"],
)
def test_allowed_names(name: str) -> None:
    body = M.replace("acme.m1", "acme.m1").encode()
    read_package(pkg({name: body}))


@pytest.mark.parametrize(
    "name",
    [
        "machines/X.yaml",
        "machines/Ab.yaml",
        "machines/a.yml",
        "machines/a.YAML",
        "machines/a.yaml.yaml.txt",
        "machines/sub/a.yaml",
        "machines/../x.yaml",
        "machines/./a.yaml",
        "machines//a.yaml",
        "/machines/a.yaml",
        "machines/-a.yaml",
        "machines/_a.yaml",
        "machines/.yaml",
        "machines/a b.yaml",
        "machines/a\u0430.yaml",
        "machines/a.yaml/",
        "machines\\a.yaml",
        "Machines/a.yaml",
        "machines/a.py",
        "machines/a.yaml.py",
        "machines/__init__.py",
    ],
)
def test_forbidden_names_rejected(name: str) -> None:
    with pytest.raises(PackageError) as ei:
        read_package(pkg({name: M.encode()}))
    assert not isinstance(ei.value, PackageMachineError) or name.endswith(".yaml")


def test_py_inside_machines_has_forbidden_code() -> None:
    with pytest.raises(PackageError) as ei:
        read_package(pkg({"machines/x.py": b"import os\n"}))
    assert getattr(ei.value, "code", None) == "package_file_forbidden"


def test_py_next_to_valid_machine_still_rejects_whole() -> None:
    with pytest.raises(PackageError):
        read_package(pkg({"machines/m1.yaml": M.encode(), "machines/x.py": b""}))


def test_symlink_entry_rejected() -> None:
    info = zipfile.ZipInfo("machines/link.yaml")
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(PackageError):
        read_package(with_info(files(), info, b"/etc/passwd"))


def test_machine_filename_with_trailing_newline_rejected() -> None:
    with pytest.raises(PackageError):
        read_package(pkg({"machines/a.yaml\n": M.encode()}))


def test_invalid_machine_rejects_whole_package_with_problems_per_file() -> None:
    bad = b"id: acme.m1\nzzz: 1\n"
    with pytest.raises(PackageMachineError) as ei:
        read_package(pkg({"machines/m1.yaml": M.encode(), "machines/bad.yaml": bad}))
    e = ei.value
    assert getattr(e, "code", None) == "package_machine_invalid"
    assert set(e.problems) == {"machines/bad.yaml"} or all("bad" in k for k in e.problems)
    ps = next(iter(e.problems.values()))
    assert ps and all(p.line >= 1 and p.col >= 1 for p in ps)
    assert {p.code for p in ps} >= {"unknown_key"}


def test_problems_listed_for_every_bad_file() -> None:
    bad = b"id: acme.m1\nzzz: 1\n"
    with pytest.raises(PackageMachineError) as ei:
        read_package(pkg({"machines/a.yaml": bad, "machines/b.yaml": bad}))
    assert len(ei.value.problems) == 2


def test_duplicate_machine_id_across_files() -> None:
    with pytest.raises(PackageMachineError) as ei:
        read_package(pkg({"machines/a.yaml": M.encode(), "machines/b.yaml": M.encode()}))
    codes = {p.code for ps in ei.value.problems.values() for p in ps}
    assert "duplicate_id" in codes


def test_machine_id_must_use_package_namespace() -> None:
    for mid in ("core.m1", "acme2.m1", "Acme.m1", "custom.m1", "acm.m1", "acme_.m1"):
        with pytest.raises(PackageMachineError) as ei:
            read_package(pkg({"machines/a.yaml": M.replace("acme.m1", mid).encode()}))
        codes = {p.code for ps in ei.value.problems.values() for p in ps}
        assert codes & {"id_namespace", "invalid_value"}, (mid, codes)


def test_machine_without_id_rejected_in_package() -> None:
    with pytest.raises(PackageMachineError):
        read_package(pkg({"machines/a.yaml": M.replace("id: acme.m1\n", "").encode()}))


def test_machine_hostile_yaml_in_package_is_machine_error_not_crash() -> None:
    hostile = {
        "alias": b"a: &x [1]\nb: *x\n",
        "deep": b"a: " + b"[" * 200 + b"]" * 200 + b"\n",
        "tag": b"a: !!python/object:os.system x\n",
        "utf16": M.encode("utf-16"),
        "bom_utf8": b"\xef\xbb\xbf" + M.encode(),
        "badutf": b"\xff\xfe\x00bad",
        "empty": b"",
        "scalar": b"42",
        "nul": b"\x00" * 10,
    }
    for label, body in hostile.items():
        try:
            read_package(pkg({"machines/h.yaml": body}))
        except PackageError:
            pass
        except Exception as e:
            pytest.fail(f"{label}: {type(e).__name__}: {e}")


def test_machine_over_64kib_rejected() -> None:
    body = (M + "description: " + "x" * 70000 + "\n").encode()
    with pytest.raises(PackageError):
        read_package(pkg({"machines/big.yaml": body}))


def test_machine_exactly_64kib_not_too_large() -> None:
    import hashlib

    head = M + "description: "
    n = 64 * 1024 - len(head.encode()) - 1
    noise = "".join(hashlib.sha256(str(i).encode()).hexdigest() for i in range(n // 64 + 1))[:n]
    body = head + noise + "\n"
    assert len(body.encode()) == 64 * 1024
    try:
        read_package(pkg({"machines/big.yaml": body.encode()}))
    except PackageMachineError as e:
        codes = {p.code for ps in e.problems.values() for p in ps}
        assert "too_large" not in codes


def test_many_machines_one_package() -> None:
    extra = {f"machines/m{i}.yaml": M.replace("acme.m1", f"acme.m{i}").encode() for i in range(150)}
    # Referencia de la misma ejecución: un paquete con una sola máquina (también calienta).
    one = {"machines/m0.yaml": M.replace("acme.m1", "acme.m0").encode()}
    t0 = time.perf_counter()
    read_package(pkg(one))
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    read_package(pkg(extra))
    assert time.perf_counter() - t0 < 4 * 150 * ref + 0.5  # lineal en el nº de máquinas


def test_zip_bomb_machine_rejected_fast() -> None:
    bomb = b"a: " + b"x" * (60 * 1024 * 1024) + b"\n"
    # Referencia de la misma ejecución: copiar la bomba una vez (rechazar por tamaño no la analiza).
    t0 = time.perf_counter()
    bytearray(bomb)
    ref = time.perf_counter() - t0
    t0 = time.perf_counter()
    with pytest.raises(PackageError):
        read_package(pkg({"machines/z.yaml": bomb}))
    assert time.perf_counter() - t0 < 20 * ref + 0.5


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_duplicate_zip_entry_names() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in files().items():
            z.writestr(n, b)
        z.writestr("machines/a.yaml", M.encode())
        z.writestr("machines/a.yaml", M.replace("acme.m1", "acme.m2").encode())
    with pytest.raises(PackageError):
        read_package(buf.getvalue())


def test_machines_dir_traversal_in_prefix_wrapped_package() -> None:
    entries = {f"acme-1.0/{k}": v for k, v in files().items()}
    entries["acme-1.0/machines/../../evil.yaml"] = M.encode()
    with pytest.raises(PackageError):
        raw = raw_zip(entries)
        read_package(raw)
