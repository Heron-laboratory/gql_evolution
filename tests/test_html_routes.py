import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.mark.parametrize(
    ("route", "title"),
    [
        ("/voyager", "GraphQL Voyager"),
        ("/doc", "Live schema"),
        ("/ui", "Live data"),
        ("/test", "GraphQL tests"),
    ],
)
def test_html_routes_serve_pages(route: str, title: str) -> None:
    response = TestClient(app).get(route)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert f"<title>{title}</title>" in response.text
