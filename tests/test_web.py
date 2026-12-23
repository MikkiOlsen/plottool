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
    assert 'data-filter="locations"' in filters.text  # search box above the points
    assert (
        'name="soil_type" value="cohesive"' in filters.text and 'value="ML" data-soil="cohesive water"' in filters.text
    )
    assert 'name="soil_type" value="water"' in filters.text

    result = client.post(
        "/run",
        data={
            "project": "DEMO-001",
            "locations": ["B001", "B002"],
            "geology": ["ML", "BZ"],
            "weathering": ["H2", "H3"],
            "figures": ["soil_mc_level", "ucs_level", "psd"],
            "tables": ["t_lnmc", "t_ucs_weth"],
            "background": "true",
        },
    )
    assert result.status_code == 200
    figures = re.findall(r'<img src="(/fig/[^"]+\.svg)"', result.text)
    assert len(figures) == 3
    assert "Moisture content of soil" in result.text and "UCS per weathering class" in result.text
    # tables carry full-precision values for "Copy table" (Excel)
    assert "Copy table" in result.text and re.search(r'data-v="[\d.]+"', result.text)

    svg = client.get(figures[0])
    assert svg.headers["content-type"].startswith("image/svg+xml")
    png = client.get(figures[0].replace(".svg", ".png") + "?download=1")
    assert png.content.startswith(b"\x89PNG") and "attachment" in png.headers["content-disposition"]

    run_id = figures[0].split("/")[2]
    assert client.get(f"/tables/{run_id}.xlsx").content.startswith(b"PK")
    archive = client.get(f"/download/{run_id}.zip")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as zf:
        names = set(zf.namelist())
        assert names == {
            f"{fmt}/{f.split('/')[3].removesuffix('.svg')}.{fmt}" for f in figures for fmt in ("svg", "png", "pdf")
        } | {"tables.xlsx"}
        assert zf.read(figures[0].replace("/fig/" + run_id, "svg").lstrip("/")) == svg.content  # same render


def test_own_axes(client):
    data = {"project": "DEMO-001", "locations": ["B001", "B002"], "figures": ["ucs_bden", "weth_dist"]}
    result = client.post("/run", data=data)
    run_id = re.search(r'<img src="/fig/(\w+)/', result.text).group(1)
    assert result.text.count('hx-post="/axes/') == 1  # the bar chart has no axes form
    before = client.get(f"/fig/{run_id}/ucs_bden.svg").content

    card = client.post(f"/axes/{run_id}/ucs_bden", data={"legend": "1", "x_axis_step": "0,5", "y_axis_log": "1"})
    assert 'name="x_axis_step" value="0,5"' in card.text
    assert 'name="y_axis_step" value="" placeholder="auto" inputmode="decimal" disabled' in card.text  # log axis
    assert web.runs[run_id]["jobs"]["ucs_bden"].kwargs["axes"] == {"x_axis": {"step": 0.5}}

    form = {"legend": "1", "y_axis_min": "0,5", "y_axis_max": "auto", "y_axis_log": "1"}
    card = client.post(f"/axes/{run_id}/ucs_bden", data=form)
    assert f'src="/fig/{run_id}/ucs_bden.svg?v=2"' in card.text and "(changed)" in card.text
    assert web.runs[run_id]["jobs"]["ucs_bden"].kwargs["axes"] == {"y_axis": {"min": 0.5, "max": "auto"}}
    assert client.get(f"/fig/{run_id}/ucs_bden.svg?v=1").content != before

    bad = client.post(f"/axes/{run_id}/ucs_bden", data={"legend": "1", "y_axis_min": "-1", "y_axis_log": "1"})
    assert "above 0" in bad.text and 'value="-1"' in bad.text  # as typed, to correct
    assert web.runs[run_id]["jobs"]["ucs_bden"].kwargs["axes"]["y_axis"]["min"] == 0.5  # unchanged

    # the form shows a negative limit with a printed minus sign, and applying it again keeps it
    card = client.post(f"/axes/{run_id}/ucs_bden", data={"legend": "1", "x_axis_min": "-10", "y_axis_log": "1"})
    assert 'name="x_axis_min" value="−10"' in card.text
    card = client.post(f"/axes/{run_id}/ucs_bden", data={"legend": "1", "x_axis_min": "−10", "y_axis_log": "1"})
    assert "not a number" not in card.text
    assert web.runs[run_id]["jobs"]["ucs_bden"].kwargs["axes"] == {"x_axis": {"min": -10}}

    # an unticked legend box draws the figure without its legend
    assert 'name="legend" value="1" checked' in card.text
    card = client.post(f"/axes/{run_id}/ucs_bden", data={"x_axis_min": "-10", "y_axis_log": "1"})
    assert web.runs[run_id]["jobs"]["ucs_bden"].kwargs["axes"] == {"legend": False, "x_axis": {"min": -10}}
    assert 'name="legend" value="1">' in card.text

    card = client.post(f"/axes/{run_id}/ucs_bden", data={"reset": "1"})
    assert "?v=6" in card.text and 'name="legend" value="1" checked' in card.text
    assert "axes" not in web.runs[run_id]["jobs"]["ucs_bden"].kwargs
    assert client.post(f"/axes/{run_id}/nope", data={}).status_code == 404

    # the next run draws a figure with the axes the browser kept; settings that no longer fit are dropped
    kept = '{"ucs_bden": {"x_axis": {"max": 3}}, "weth_dist": {"y_axis": {"max": 1}}, "junk": 1}'
    client.post("/run", data={**data, "axes": kept})
    jobs = next(reversed(web.runs.values()))["jobs"]
    assert jobs["ucs_bden"].kwargs["axes"] == {"x_axis": {"max": 3}} and "axes" not in jobs["weth_dist"].kwargs
    assert client.post("/run", data={**data, "axes": "not json"}).status_code == 200


def test_own_titles(client):
    data = {"project": "DEMO-001", "locations": ["B001", "B002"], "figures": ["ucs_bden"]}
    run_id = re.search(r'<img src="/fig/(\w+)/', client.post("/run", data=data).text).group(1)
    job = web.runs[run_id]["jobs"]["ucs_bden"]
    legacy = web.chart_format(job.kwargs["legacy"])
    # as the form sends it: a field left as the legacy text is no setting of the user's own
    x_title = legacy["x_axis"]["title"]["text"]
    assert f'name="x_axis_title" value="{x_title}"' in client.post(f"/axes/{run_id}/ucs_bden", data={"reset": "1"}).text
    form = {"legend": "1", "title": " My UCS ", "x_axis_title": x_title, "y_axis_title": ""}
    form |= {f"{key}_log": "1" for key in ("x_axis", "y_axis") if legacy[key].get("log")}
    card = client.post(f"/axes/{run_id}/ucs_bden", data=form)
    assert job.kwargs["axes"] == {"title": "My UCS", "y_axis": {"title": ""}}  # the emptied field: no title
    assert 'name="title" value="My UCS"' in card.text and 'name="y_axis_title" value=""' in card.text
    assert "My UCS" in client.get(f"/fig/{run_id}/ucs_bden.svg?v=2").text


def test_figure_language(client):
    page = client.get("/")
    assert 'class="lang-switch"' in page.text and 'name="lang"' in page.text
    data = {"project": "DEMO-001", "locations": ["B001", "B002"], "figures": ["vane_level"], "lang": "da"}
    result = client.post("/run", data=data)
    run_id = re.search(r'<img src="/fig/(\w+)/', result.text).group(1)
    # the run made in Danish points its figure, downloads and zip at the Danish figures
    assert f'<img src="/fig/{run_id}/vane_level.svg?lang=da"' in result.text
    assert f'href="/fig/{run_id}/vane_level.pdf?lang=da&amp;download=1"' in result.text
    assert f'href="/download/{run_id}.zip?lang=da"' in result.text
    danish = client.get(f"/fig/{run_id}/vane_level.svg?lang=da").content
    english = client.get(f"/fig/{run_id}/vane_level.svg").content
    assert "Vingeforsøg".encode() in danish and b"Vane test results" in english
    assert client.get(f"/fig/{run_id}/vane_level.svg?lang=de").status_code == 422
    with zipfile.ZipFile(io.BytesIO(client.get(f"/download/{run_id}.zip?lang=da").content)) as zf:
        assert zf.read("svg/vane_level.svg") == danish

    # new axes are drawn in the language shown, and the figure is drawn again in both
    card = client.post(f"/axes/{run_id}/vane_level", data={"legend": "1", "y_axis_max": "auto", "lang": "da"})
    assert f'src="/fig/{run_id}/vane_level.svg?lang=da&amp;v=1"' in card.text
    assert not web.runs[run_id]["cache"]
    assert client.post("/run", data={**data, "lang": "de"}).status_code == 422


def test_unknown_run_is_404(client):
    assert client.get("/fig/nope/ucs_level.svg").status_code == 404
    assert client.get("/download/nope.zip").status_code == 404


def test_nothing_selected_gives_message(client):
    result = client.post("/run", data={"project": "DEMO-001", "figures": ["psd"]})
    assert "Select at least one point" in result.text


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

    result = file_client.post(
        "/run",
        data={
            "project": "DEMO-CMP",
            "source": source,
            "locations": ["B001", "B002", "E001"],
            "figures": ["soil_mc_level", "ucs_level"],
            "tables": ["t_lnmc"],
        },
    )
    figures = re.findall(r'<img src="(/fig/[^"]+\.svg)"', result.text)
    assert len(figures) == 2 and "My export.xlsx" in result.text
    assert file_client.get(figures[0]).headers["content-type"].startswith("image/svg+xml")


def test_figures_without_data_are_listed(file_client, export_bytes):
    _, source = _upload(file_client, export_bytes)
    result = file_client.post(
        "/run", data={"project": "DEMO-CMP", "source": source, "locations": ["no-such-point"], "figures": ["ucs_level"]}
    )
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
    assert (
        "has expired"
        in file_client.post(
            "/run", data={"project": "DEMO-CMP", "source": "gone", "locations": ["B001"], "figures": ["psd"]}
        ).text
    )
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
    _upload(client, export_bytes)
    page = client.get("/")
    assert "DEMO-001" in page.text  # the database is still the default
    upload, _ = _upload(client, export_bytes)
    assert "Use the database" in upload.text
    assert "DEMO-001" in client.get("/source").text
