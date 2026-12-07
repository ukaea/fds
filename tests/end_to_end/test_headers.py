import httpx2 as httpx
import pytest

from tests.end_to_end.conftest import FDS_URL

pytestmark = pytest.mark.end_to_end


def test_fds_does_not_name_its_server_software(http_client: httpx.Client):
    response = http_client.get(f"{FDS_URL}/facilities/")

    assert response.status_code == 200
    assert "server" not in response.headers


def test_an_answer_to_a_request_with_a_token_is_not_stored(
    http_client: httpx.Client, admin_headers: dict[str, str]
):
    response = http_client.get(f"{FDS_URL}/facilities/", headers=admin_headers)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
