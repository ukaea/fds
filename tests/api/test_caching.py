from fastapi.testclient import TestClient


def test_an_answer_to_a_request_with_a_token_is_not_stored(
    test_client: TestClient, admin_user_token: dict[str, str]
):
    response = test_client.get("/v1/facilities/", headers=admin_user_token)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_a_refusal_of_a_token_is_not_stored(test_client: TestClient):
    response = test_client.get(
        "/v1/facilities/", headers={"Authorization": "Bearer not-a-token"}
    )

    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"


def test_an_anonymous_answer_is_left_as_it_was(test_client: TestClient):
    response = test_client.get("/v1/facilities/")

    assert response.status_code == 200
    assert "cache-control" not in response.headers
