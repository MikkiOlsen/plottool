import pytest

from plottool.data.db import connection
from plottool.demo_data import make_demo_db


@pytest.fixture(scope="session")
def demo_url(tmp_path_factory):
    path = make_demo_db(tmp_path_factory.mktemp("db") / "demo.sqlite", "small")
    return f"sqlite:///{path}"


@pytest.fixture
def conn(demo_url):
    with connection(demo_url) as c:
        yield c
