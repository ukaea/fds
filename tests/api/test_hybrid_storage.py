from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.models.experiment import Experiment
from fds.models.facility import Facility
from tests.conftest import resource


def test_hybrid_storage_fields(
    test_client: TestClient, session: Session, admin_user_token: dict[str, str]
):
    # 1. Create Context (Facility & Experiment)
    facility = Facility(
        name="test-facility-hybrid", description="Hybrid Storage Test Facility"
    )
    session.add(facility)
    session.commit()

    experiment = Experiment(id="1001", facility_name=facility.name)
    session.add(experiment)
    session.commit()

    # 2. Create Dataset with Hybrid Storage fields
    dataset_data = {
        "name": "hybrid_dataset",
        "level": 1,
        "url": "s3://bucket/hybrid",
        "facility_name": facility.name,
        "experiment_id": experiment.id,
        "media_type": "application/vnd.icechunk+zarr",
        "format": "icechunk",
        "title": "Hybrid Storage Dataset",
    }

    # We use the API to create it to ensure the Pydantic model accepts the fields
    # Note: We must use the admin_user_token to be authorized
    response = test_client.post(
        f"/v1/facilities/{facility.name}/experiments/{experiment.id}/datasets/",
        json=dataset_data,
        headers=admin_user_token,
    )
    assert response.status_code == 201
    data = response.json()
    assert data["media_type"] == "application/vnd.icechunk+zarr"
    assert data["format"] == "icechunk"
    dataset_id = data["id"]

    # 3. Retrieve content negotiation (JSON-LD) — by ID
    response = test_client.get(
        f"/v1/datasets/{dataset_id}",
        headers={"Accept": "application/ld+json"},
    )
    assert response.status_code == 200
    ld_data = resource(response.json())

    # 4. Verify JSON-LD mapping — media_type and format now live in dcat:distribution
    assert "dcat:distribution" in ld_data
    assert len(ld_data["dcat:distribution"]) == 1
    dist = ld_data["dcat:distribution"][0]
    assert dist["dcat:mediaType"] == "application/vnd.icechunk+zarr"
    assert dist["dct:format"] == "icechunk"
    # S3 URIs: accessURL = FDS credential-vending endpoint, downloadURL = raw storage URI
    assert dist["dcat:accessURL"] == f"http://testserver/datasets/{dataset_id}"
    assert dist["dcat:downloadURL"] == "s3://bucket/hybrid"
    # Top-level dcat:downloadURL shorthand is HTTP/S only — not emitted for S3
    assert "dcat:downloadURL" not in ld_data
