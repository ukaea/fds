"""The service is up, serves its API, and round-trips a resource."""

import re

import httpx2 as httpx
import pytest

from tests.end_to_end.conftest import FDS_URL

pytestmark = pytest.mark.end_to_end

ROOT = FDS_URL.removesuffix("/v1")


def test_health_is_served(http_client: httpx.Client):
    response = http_client.get(f"{ROOT}/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_openapi_describes_the_api(http_client: httpx.Client):
    response = http_client.get(f"{ROOT}/openapi.json")
    assert response.status_code == 200
    assert "/v1/facilities/" in response.json()["paths"]


def test_the_explorer_serves_its_own_files(http_client: httpx.Client):
    page = http_client.get(f"{ROOT}/docs")
    files = re.findall(r'(?:src|href)="([^"]*)"', page.text)

    assert page.status_code == 200
    assert [http_client.get(f"{ROOT}{path}").status_code for path in files] == [
        200,
        200,
        200,
    ]


def test_public_metadata_is_readable_without_a_token(
    http_client: httpx.Client, facility
):
    created = facility(access_level="public")

    response = http_client.get(f"{FDS_URL}/facilities/{created['name']}")
    assert response.status_code == 200
    assert response.json()["name"] == created["name"]


def test_create_read_delete_round_trip(
    http_client: httpx.Client, admin_headers: dict[str, str], facility
):
    """Writes reach the database and are visible on a later request."""
    created = facility()
    name = created["name"]

    listed = http_client.get(f"{FDS_URL}/facilities/", headers=admin_headers)
    assert listed.status_code == 200
    assert name in {d["name"] for d in listed.json()}

    removed = http_client.delete(f"{FDS_URL}/facilities/{name}", headers=admin_headers)
    assert removed.status_code == 204
    assert http_client.get(f"{FDS_URL}/facilities/{name}").status_code == 404


def test_json_ld_is_served_when_negotiated(
    http_client: httpx.Client, admin_headers: dict[str, str], facility
):
    created = facility(access_level="public")

    response = http_client.get(
        f"{FDS_URL}/facilities/{created['name']}",
        headers={"Accept": "application/ld+json"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/ld+json")

    body = response.json()
    assert "@context" in body
    # Identifiers are built from the host the request arrived on, so they name
    # whatever address this deployment is reached at.
    facility = next(n for n in body["@graph"] if n["@type"] == "dcat:Catalog")
    assert facility["@id"].endswith(f"/facilities/{created['name']}")
