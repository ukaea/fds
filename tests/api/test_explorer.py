import re

from fastapi.testclient import TestClient


def test_the_explorer_loads_its_files_from_fds(test_client: TestClient):
    response = test_client.get("/docs")

    assert response.status_code == 200
    assert re.findall(r'(?:src|href)="([^"]*)"', response.text) == [
        "/docs/assets/swagger-ui.css",
        "/docs/assets/icon.svg",
        "/docs/assets/swagger-ui-bundle.js",
    ]


def test_the_explorer_sends_the_openapi_address_to_no_validator(
    test_client: TestClient,
):
    response = test_client.get("/docs")

    assert '"validatorUrl": null' in response.text


def test_there_is_no_redoc_page(test_client: TestClient):
    response = test_client.get("/redoc")

    assert response.status_code == 404
