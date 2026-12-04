import uuid

import httpx2 as httpx
import pytest

pytestmark = pytest.mark.end_to_end


def test_the_ui_refuses_a_write_from_another_site(http_client: httpx.Client, ui_url):
    response = http_client.post(
        f"{ui_url}/api/v1/devices",
        headers={"Origin": "https://elsewhere.example.org"},
        json={
            "name": f"smoke-{uuid.uuid4().hex[:10]}",
            "description": "refused by the UI before it reaches FDS",
            "type": "tokamak",
            "access_level": "public",
        },
    )

    assert response.status_code == 403, response.text


def test_the_ui_passes_on_a_write_from_its_own_pages(http_client: httpx.Client, ui_url):
    response = http_client.post(
        f"{ui_url}/api/v1/devices",
        headers={"Origin": ui_url},
        json={
            "name": f"smoke-{uuid.uuid4().hex[:10]}",
            "description": "refused by FDS, since no one is signed in",
            "type": "tokamak",
            "access_level": "public",
        },
    )

    # FDS's answer to a write from someone not signed in, so the UI forwarded it.
    assert response.status_code == 401, response.text
