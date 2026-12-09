import os

import pytest
from hypothesis import settings

from plottool.data.db import connection
from plottool.demo_data import make_demo_db

# "mutation" (tools/mutation.py): fewer examples, and the same ones every run, so a mutant is
# killed or not killed for the same reason each time
settings.register_profile("default", max_examples=60)
settings.register_profile("mutation", max_examples=15, derandomize=True, database=None)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


@pytest.fixture(scope="session")
def demo_url(tmp_path_factory):
    path = make_demo_db(tmp_path_factory.mktemp("db") / "demo.sqlite", "small")
    return f"sqlite:///{path}"


@pytest.fixture
def conn(demo_url):
    with connection(demo_url) as c:
        yield c
