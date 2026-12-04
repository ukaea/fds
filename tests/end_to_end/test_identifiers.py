"""Every identifier FDS publishes must resolve.

The `@id` values in the semantic projection are what other catalogues store,
what provenance links point at, and what a DOI would eventually resolve to. An
identifier that 404s, or that quietly answers with the wrong resource, is worse
than none: a consumer cannot tell it has been misled.

This walks a real JSON-LD response and dereferences every identifier under the
service's own base URL, so a new one cannot be added without a route to serve
it.
"""

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

import httpx2 as httpx
import pytest

from tests.end_to_end.conftest import FDS_URL

pytestmark = pytest.mark.end_to_end


def about(document: dict[str, Any]) -> dict[str, Any]:
    """The node a document is about.

    Facilities, experiments, datasets and collections arrive as an `@graph` of the
    resource and FDS's catalogue record of it; sources and activities as one
    node.
    """
    graph = document.get("@graph")
    if graph is None:
        return document
    return next(n for n in graph if n["@type"] != "dcat:CatalogRecord")


def service_root(document: dict[str, Any]) -> str:
    """Where the service publishes its names, as the document itself reports.

    Not the API's address. `FDS_BASE_URL` names the service, and a deployment
    serves the API on a hostname of its own, so the two differ.
    """
    parsed = urlsplit(str(about(document)["@id"]))
    return f"{parsed.scheme}://{parsed.netloc}"


def identifiers(node: Any, root: str, found: set[str] | None = None) -> set[str]:
    """Every "@id" anywhere in a JSON-LD document that names this service."""
    found = set() if found is None else found
    if isinstance(node, dict):
        value = node.get("@id")
        if isinstance(value, str) and value.startswith(root):
            found.add(value)
        for child in node.values():
            identifiers(child, root, found)
    elif isinstance(node, list):
        for child in node:
            identifiers(child, root, found)
    return found


@pytest.fixture
def dataset_with_provenance(
    http_client: httpx.Client, admin_headers: dict[str, str], facility
) -> Iterator[dict]:
    """A dataset carrying the relations that pull other entities into its JSON-LD.

    The source and activity are not facility-scoped, so removing the facility does
    not take them with it and this has to clean them up itself.
    """
    created = facility(access_level="public")
    name = created["name"]

    experiment = http_client.post(
        f"{FDS_URL}/facilities/{name}/experiments",
        headers=admin_headers,
        json={"id": "1", "access_level": "public"},
    )
    assert experiment.status_code == 201, experiment.text

    source = http_client.post(
        f"{FDS_URL}/sources/",
        headers=admin_headers,
        json={"name": f"{name}-code", "kind": "software"},
    )
    assert source.status_code == 201, source.text

    activity = http_client.post(
        f"{FDS_URL}/activities/",
        headers=admin_headers,
        json={"source_id": source.json()["id"], "activity_type": "simulation"},
    )
    assert activity.status_code == 201, activity.text

    upstream = http_client.post(
        f"{FDS_URL}/facilities/{name}/experiments/1/datasets",
        headers=admin_headers,
        json={"name": "raw", "level": 0, "url": "s3://example/raw"},
    )
    assert upstream.status_code == 201, upstream.text

    derived = http_client.post(
        f"{FDS_URL}/facilities/{name}/experiments/1/datasets",
        headers=admin_headers,
        json={
            "name": "processed",
            "level": 1,
            "url": "s3://example/processed",
            "activity_id": activity.json()["id"],
            "derived_from": [{"source_dataset_id": upstream.json()["id"]}],
        },
    )
    assert derived.status_code == 201, derived.text

    yield derived.json()

    # After the facility fixture has removed the datasets that referenced them.
    for endpoint in (
        f"activities/{activity.json()['id']}",
        f"sources/{source.json()['id']}",
    ):
        removed = http_client.delete(f"{FDS_URL}/{endpoint}", headers=admin_headers)
        assert removed.status_code in (204, 404), removed.text


def test_every_published_identifier_resolves(
    http_client: httpx.Client, admin_headers: dict[str, str], dataset_with_provenance
):
    response = http_client.get(
        f"{FDS_URL}/datasets/{dataset_with_provenance['id']}",
        headers={**admin_headers, "Accept": "application/ld+json"},
    )
    assert response.status_code == 200

    document = response.json()
    published = identifiers(document, service_root(document))
    # The dataset, its activity, the source that ran it, and its upstream.
    assert len(published) >= 4, published
    # None of them names an API route: a version belongs to the contract, not
    # to the thing being named.
    assert not any("/v1/" in identifier for identifier in published), published

    for identifier in sorted(published):
        # A catalogue record is named by a fragment of its resource's address,
        # so it resolves to the document that holds it.
        address = identifier.partition("#")[0]
        resolved = http_client.get(
            address, headers={**admin_headers, "Accept": "application/ld+json"}
        )
        assert resolved.status_code == 200, f"{identifier} -> {resolved.status_code}"
        body = resolved.json()
        # A name lookup answers with a list, and an empty one at that: the
        # identifier would look fine and name nothing.
        assert isinstance(body, dict), f"{identifier} did not resolve to one resource"
        assert resolved.headers["content-type"].startswith("application/ld+json")
        assert about(body)["@id"] == address, "resolved to a different identifier"


def test_identifiers_answer_a_browser_with_a_page(
    http_client: httpx.Client, admin_headers: dict[str, str], dataset_with_provenance
):
    """The same address a machine reads as JSON-LD is a landing page to a person.

    A DOI has to resolve to something readable, so the service address answers
    both. Asking for JSON-LD is what separates them.
    """
    response = http_client.get(
        f"{FDS_URL}/datasets/{dataset_with_provenance['id']}",
        headers={**admin_headers, "Accept": "application/ld+json"},
    )
    identifier = about(response.json())["@id"]

    page = http_client.get(identifier, headers={**admin_headers, "Accept": "text/html"})

    assert page.status_code == 200, f"{identifier} -> {page.status_code}"
    assert page.headers["content-type"].startswith("text/html")


def test_the_catalogue_identifier_resolves(
    http_client: httpx.Client, admin_headers: dict[str, str]
):
    ld = {**admin_headers, "Accept": "application/ld+json"}
    identifier = http_client.get(f"{FDS_URL}/catalog", headers=ld).json()["@id"]
    assert "/v1/" not in identifier

    resolved = http_client.get(identifier, headers=ld)
    # A person is sent on to the facilities the catalogue lists.
    page = http_client.get(
        identifier,
        headers={**admin_headers, "Accept": "text/html"},
        follow_redirects=True,
    )

    assert resolved.status_code == 200, f"{identifier} -> {resolved.status_code}"
    assert resolved.json()["@id"] == identifier
    assert page.status_code == 200, f"{identifier} -> {page.status_code}"
    assert page.headers["content-type"].startswith("text/html")
