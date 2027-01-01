import os
from collections.abc import Iterator

import psycopg
import pytest


@pytest.fixture
def connection() -> Iterator[psycopg.Connection]:
    url = os.environ.get("CTXCHECK_DATABASE_URL")
    if not url:
        if os.environ.get("CI"):
            pytest.fail("CI must provide CTXCHECK_DATABASE_URL")
        pytest.skip("CTXCHECK_DATABASE_URL is not set")
    with psycopg.connect(url, autocommit=True) as conn:
        yield conn
