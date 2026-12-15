from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.mark.parametrize(
    ("route", "filename"),
    [
        ("/voyager", "voyager.html"),
        ("/doc", "liveschema.html"),
        ("/ui", "livedata.html"),
        ("/test", "tests.html"),
    ],
)
def test_html_routes_serve_pages(route: str, filename: str) -> None:
    response = TestClient(app).get(route)
    html_file = Path(__file__).resolve().parents[1] / "src" / "Htmls" / filename

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.content == html_file.read_bytes()
