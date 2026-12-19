"""El estado de un informe no trae la imagen ni el fichero (hallazgo F2 del escaneo)."""

import re
from typing import Any

from sqlalchemy import event

from rastro_api.db.base import get_engine
from tests.conftest import Client
from tests.test_reports_api import generate, graph_with, png_b64


async def test_el_estado_del_informe_no_carga_blobs(admin: Client) -> None:
    _, gid = await graph_with(admin, "ejemplo.com")
    rep = await generate(admin, gid, image_png=png_b64())
    seen: list[str] = []

    def spy(conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    sync = get_engine().sync_engine
    event.listen(sync, "before_cursor_execute", spy)
    try:
        st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    finally:
        event.remove(sync, "before_cursor_execute", spy)
    assert st["available"] is True and st["status"] == "done"
    selects = [s for s in seen if s.lstrip().upper().startswith("SELECT") and "report_jobs" in s]
    assert selects
    blob = re.compile(r"report_jobs\.(image|file)\b(?! IS NOT NULL)")
    assert not any(blob.search(s) for s in selects), selects
    assert (await admin.get(f"/api/reports/{rep['id']}/file")).status_code == 200
    st = (await admin.get(f"/api/reports/{rep['id']}")).json()
    assert st["available"] is False
