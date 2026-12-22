"""F7: el DTD se rechaza al analizar, no por un prefijo (comentario enorme, UTF-16)."""

from pathlib import Path

import pytest
from sanctions_tests_helpers import parse_file

UN_BODY = (
    "<INDIVIDUALS><INDIVIDUAL><DATAID>1</DATAID><FIRST_NAME>A</FIRST_NAME>"
    "</INDIVIDUAL></INDIVIDUALS>"
)
DATASETS = [
    ("sanctions.eu_fsf", "export", '<sanctionEntity logicalId="1"/>'),
    ("sanctions.ofac_sdn", "sdnList", "<sdnEntry><uid>1</uid><lastName>X</lastName></sdnEntry>"),
    ("sanctions.un_sc", "CONSOLIDATED_LIST", UN_BODY),
]
DTD = '<!DOCTYPE {root} [<!ENTITY e "{boom}">]>'


@pytest.mark.parametrize(("dataset", "root", "body"), DATASETS)
def test_doctype_after_huge_comment_is_rejected(
    dataset: str, root: str, body: str, tmp_path: Path
) -> None:
    xml = (
        '<?xml version="1.0"?><!--' + "x" * (70 * 1024) + "-->"
        f"{DTD.format(root=root, boom='aaaa')}<{root}>{body}</{root}>"
    )
    path = tmp_path / "x.xml"
    path.write_text(xml)
    with pytest.raises(ValueError):
        parse_file(dataset, path)


@pytest.mark.parametrize(("dataset", "root", "body"), DATASETS)
def test_utf16_bom_doctype_is_rejected(dataset: str, root: str, body: str, tmp_path: Path) -> None:
    xml = f'<?xml version="1.0" encoding="UTF-16"?>{DTD.format(root=root, boom="aaaa")}'
    xml += f"<{root}>{body}</{root}>"
    path = tmp_path / "x.xml"
    path.write_bytes(xml.encode("utf-16"))  # con BOM
    with pytest.raises(ValueError):
        parse_file(dataset, path)
