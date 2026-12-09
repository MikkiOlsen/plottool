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


@pytest.fixture(scope="module")
def export_bytes(tmp_path_factory):
    from plottool.demo_data import make_demo_export

    return make_demo_export(tmp_path_factory.mktemp("export") / "export.xlsx", boreholes=2).read_bytes()


@pytest.fixture
def file_client(monkeypatch):
    """The app as it runs until the server: no database, uploaded export files only."""
    monkeypatch.setattr(web, "DB_URL", None)
    with TestClient(web.app) as c:
        yield c


def _upload(client, content, name="export.xlsx"):
    page = client.post("/upload", files={"file": (name, content)})
    match = re.search(r'name="source" value="([0-9a-f]+)"', page.text)
    return page, match and match.group(1)


def test_upload_flow(file_client, export_bytes):
    page = file_client.get("/")
    assert page.status_code == 200 and "Upload an export file" in page.text and 'name="project"' not in page.text

    upload, source = _upload(file_client, export_bytes, "My export.xlsx")
    assert source and "DEMO-CMP" in upload.text and "My export.xlsx" in upload.text
    assert "Data check" in upload.text and "all read" in upload.text

    filters = file_client.get("/filters", params={"project": "DEMO-CMP", "source": source})
    assert "B001" in filters.text and "E001" in filters.text

    result = file_client.post("/run", data={
        "project": "DEMO-CMP", "source": source, "locations": ["B001", "B002", "E001"],
        "figures": ["soil_mc_level", "ucs_level"], "tables": ["t_lnmc"]})
    figures = re.findall(r'<img src="(/fig/[^"]+\.svg)"', result.text)
    assert len(figures) == 2 and "My export.xlsx" in result.text
    assert file_client.get(figures[0]).headers["content-type"].startswith("image/svg+xml")


def test_figures_without_data_are_listed(file_client, export_bytes):
    _, source = _upload(file_client, export_bytes)
    result = file_client.post("/run", data={
        "project": "DEMO-CMP", "source": source, "locations": ["no-such-point"], "figures": ["ucs_level"]})
    assert "No data for these figures" in result.text


def test_upload_rejects_wrong_files(file_client, monkeypatch, export_bytes):
    page, source = _upload(file_client, b"LOCA_ID;LOCA_FDEP", "export.csv")
    assert source is None and "Choose an .xlsx file" in page.text
    page, source = _upload(file_client, b"not a workbook")
    assert source is None and "AGS export workbook" in page.text

    import xlsxwriter
    buf = io.BytesIO()
    with xlsxwriter.Workbook(buf) as wb:
        wb.add_worksheet("GEOL").write_row(0, 0, ["LOCA_ID", "GEOL_TOP"])
    page, source = _upload(file_client, buf.getvalue())
    assert source is None and "AGS export workbook" in page.text

    monkeypatch.setattr(web, "MAX_UPLOAD_MB", 0)
    page, source = _upload(file_client, export_bytes)
    assert source is None and "larger than 0 MB" in page.text
    assert not web.sources


def test_expired_and_evicted_sources(file_client, monkeypatch, export_bytes):
    assert "Upload an export file first" in file_client.post("/run", data={"figures": ["psd"]}).text
    assert "has expired" in file_client.post("/run", data={
        "project": "DEMO-CMP", "source": "gone", "locations": ["B001"], "figures": ["psd"]}).text
    assert file_client.get("/filters", params={"project": "DEMO-CMP", "source": "gone"}).status_code == 404

    monkeypatch.setattr(web, "MAX_SOURCES", 1)
    _, first = _upload(file_client, export_bytes)
    folder = web.Path(web.sources[first]["path"]).parent
    _, second = _upload(file_client, export_bytes)
    assert first not in web.sources and second in web.sources and not folder.exists()


def test_uploads_are_deleted_when_the_app_stops(monkeypatch, export_bytes):
    monkeypatch.setattr(web, "DB_URL", None)
    with TestClient(web.app) as c:
        _, source = _upload(c, export_bytes)
        folder = web.Path(web.sources[source]["path"]).parent
        assert folder.exists()
    assert not folder.exists() and not web.sources


def test_database_and_upload_side_by_side(client, export_bytes):
    _, source = _upload(client, export_bytes)
    page = client.get("/")
    assert "DEMO-001" in page.text  # the database is still the default
    upload, _ = _upload(client, export_bytes)
    assert "Use the database" in upload.text
    assert "DEMO-001" in client.get("/source").text
