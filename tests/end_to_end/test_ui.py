import re
import uuid

import httpx2 as httpx
import pytest

pytestmark = pytest.mark.end_to_end


def test_the_ui_refuses_a_write_from_another_site(http_client: httpx.Client, ui_url):
    response = http_client.post(
        f"{ui_url}/api/v1/facilities",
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
        f"{ui_url}/api/v1/facilities",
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


def test_each_page_gets_a_fresh_nonce(http_client: httpx.Client, ui_url):
    first = http_client.get(f"{ui_url}/datasets")
    second = http_client.get(f"{ui_url}/datasets")
    policy = first.headers["content-security-policy"]
    (nonce,) = set(re.findall(r"'nonce-([^']+)'", policy))

    assert f'nonce="{nonce}"' in first.text
    assert second.headers["content-security-policy"] != policy
    assert "content-security-policy-report-only" not in first.headers


def test_a_missing_page_has_no_style_the_policy_refuses(
    http_client: httpx.Client, ui_url
):
    response = http_client.get(f"{ui_url}/no-such-page")
    policy = response.headers["content-security-policy"]
    (nonce,) = set(re.findall(r"'nonce-([^']+)'", policy))

    assert response.status_code == 404
    assert all(
        f'nonce="{nonce}"' in tag for tag in re.findall(r"<style[^>]*>", response.text)
    )


def test_the_ui_does_not_name_its_server_software(http_client: httpx.Client, ui_url):
    response = http_client.get(f"{ui_url}/datasets")

    assert response.status_code == 200
    assert "x-powered-by" not in response.headers
