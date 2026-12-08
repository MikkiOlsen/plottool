import io
import re
import zipfile

import pytest
from fastapi.testclient import TestClient

from plottool.web import app as web


@pytest.fixture
def client(demo_url, monkeypatch):
    monkeypatch.setattr(web, "DB_URL", demo_url)
    with TestClient(web.app) as c:
        yield c


def test_full_flow(client):
    page = client.get("/")
    assert page.status_code == 200 and "DEMO-001" in page.text and "Plasticity chart" in page.text
    assert client.get("/static/niras.png").content[1:4] == b"PNG"

    filters = client.get("/filters", params={"project": "DEMO-001"})
    assert "B001" in filters.text and "BZ" in filters.text and "H2" in filters.text

    result = client.post("/run", data={
        "project": "DEMO-001",
        "locations": ["B001", "B002"],
        "geology": ["ML", "BZ"],
        "weathering": ["H2", "H3"],
        "figures": ["soil_mc_level", "ucs_level", "psd"],
        "tables": ["t_lnmc", "t_ucs_weth"],
        "background": "true",
    })
    assert result.status_code == 200
    figures = re.findall(r'<img src="(/fig/[^"]+\.svg)"', result.text)
    assert len(figures) == 3
    assert "Moisture content of soil" in result.text and "UCS per weathering class" in result.text
    # tables carry full-precision values for "Copy for Excel"
    assert "Copy for Excel" in result.text and re.search(r'data-v="[\d.]+"', result.text)

    svg = client.get(figures[0])
    assert svg.headers["content-type"].startswith("image/svg+xml")
    png = client.get(figures[0].replace(".svg", ".png") + "?download=1")
    assert png.content.startswith(b"\x89PNG") and "attachment" in png.headers["content-disposition"]

    run_id = figures[0].split("/")[2]
    assert client.get(f"/tables/{run_id}.xlsx").content.startswith(b"PK")
    archive = client.get(f"/download/{run_id}.zip")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zf:
        names = set(zf.namelist())
        assert names == {f"{fmt}/{f.split('/')[3].removesuffix('.svg')}.{fmt}"
                         for f in figures for fmt in ("svg", "png", "pdf")} | {"tables.xlsx"}
        assert zf.read(figures[0].replace("/fig/" + run_id, "svg").lstrip("/")) == svg.content  # same render


def test_unknown_run_is_404(client):
    assert client.get("/fig/nope/ucs_level.svg").status_code == 404
    assert client.get("/download/nope.zip").status_code == 404


def test_nothing_selected_gives_message(client):
    result = client.post("/run", data={"project": "DEMO-001", "figures": ["psd"]})
    assert "Select at least one location" in result.text
