import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.core.config import config
from fds.models.facility import Facility
from fds.models.policy import AccessLevel


def test_metadata_persistence(session: Session):
    """
    Test that DCAT metadata fields (title, description, publisher) are correctly saved.
    """
    # Create a facility with metadata
    facility = Facility(
        name="test-facility-dcat",
        title="Test Facility Title",
        description="A test facility for DCAT verification",
        publisher="Test Publisher",
        access_level=AccessLevel.PUBLIC,
    )
    session.add(facility)
    session.commit()
    session.refresh(facility)

    assert facility.title == "Test Facility Title"
    assert facility.description == "A test facility for DCAT verification"
    assert facility.publisher == "Test Publisher"
    assert facility.created_at is not None
    assert facility.updated_at is not None


def test_get_catalog(test_client: TestClient, session: Session):
    """
    Test the /v1/catalog endpoint returns valid JSON-LD structure.
    """
    public_facility = Facility(
        name="mast",
        title="MAST Upgrade",
        description="Mega Ampere Spherical Tokamak",
        publisher="UKAEA",
        access_level=AccessLevel.PUBLIC,
    )
    restricted_facility = Facility(
        name="private-facility",
        title="Private Facility",
        description="Restricted facility metadata",
        publisher="Private Publisher",
        access_level=AccessLevel.RESTRICTED,
    )
    session.add(public_facility)
    session.add(restricted_facility)
    session.commit()

    response = test_client.get("/v1/catalog")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/ld+json"
    data = response.json()

    # Check Root Catalog properties
    assert data["@context"] is not None
    assert data["@type"] == "dcat:Catalog"
    assert data["title"] == "Fusion Data Service Catalog"

    # Check Sub-catalogs (Facilities)
    sub_catalogs = data.get("dcat:catalog", [])
    assert len(sub_catalogs) > 0

    mast_entry = next(
        (item for item in sub_catalogs if item["identifier"] == "mast"), None
    )
    assert mast_entry is not None
    assert mast_entry["@type"] == "dcat:Catalog"
    assert mast_entry["title"] == "MAST Upgrade"
    assert mast_entry["publisher"] == "UKAEA"

    private_entry = next(
        (item for item in sub_catalogs if item["identifier"] == "private-facility"),
        None,
    )
    assert private_entry is None


def test_catalog_is_named_without_the_api_version(
    test_client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(config, "base_url", "https://fds.example.org")

    by_api = test_client.get("/v1/catalog")
    by_identifier = test_client.get("/catalog")

    assert by_api.json()["@id"] == "https://fds.example.org/catalog"
    assert by_identifier.status_code == 200
    assert by_identifier.headers["content-type"] == "application/ld+json"
    assert by_identifier.json() == by_api.json()
