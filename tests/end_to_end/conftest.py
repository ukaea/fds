"""Fixtures for the end-to-end suite.

These tests drive a running FDS over HTTP and assert nothing about its
internals, so the same suite runs against a container in CI and against a real
deployment as its smoke test:

    FDS_URL=https://api.example.org/v1 uv run pytest -m end_to_end

They prove the pieces are wired together: the app starts, the database is
migrated, tokens are verified, responses are serialised, content negotiation
works. Behaviour is tested in process, where it is faster and can be examined
more closely.

A token is needed for the tests that write. Either supply one:

    FDS_TOKEN=<jwt>

or point at a private key whose public half the target trusts, which is what
the local stack is set up for (see the README):

    FDS_SIGNING_KEY=dev/local-issuer.key    # the default

Tokens name the key by its thumbprint, as scripts/mint-token.py does. A key
pair made before it did has the ID local-1: regenerate it, or put a token from
`mint --key-id local-1` in FDS_TOKEN.

Without either, the tests that write are skipped and the read-only ones still
run, so the suite is usable against a deployment where you hold no key.

Everything these tests create, they delete.
"""

import base64
import hashlib
import json
import os
import uuid
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import httpx2 as httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from jwt.algorithms import RSAAlgorithm

FDS_URL = os.environ.get("FDS_URL", "http://localhost:8000/v1")
SIGNING_KEY = Path(os.environ.get("FDS_SIGNING_KEY", "dev/local-issuer.key"))
ISSUER = os.environ.get("FDS_TOKEN_ISSUER", "urn:fds:local")
AUDIENCE = os.environ.get("FDS_TOKEN_AUDIENCE", "fds")


def key_id(public_key) -> str:
    """The key's RFC 7638 thumbprint, the ID scripts/mint-token.py gives it."""
    jwk = json.loads(RSAAlgorithm.to_jwk(public_key))
    members = json.dumps(
        {"e": jwk["e"], "kty": "RSA", "n": jwk["n"]},
        separators=(",", ":"),
        sort_keys=True,
    )
    digest = hashlib.sha256(members.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def sign(key, *, roles: list[str], issuer: str = ISSUER) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": issuer,
            "sub": "end-to-end-tests",
            "aud": AUDIENCE,
            "roles": roles,
            "iat": now,
            "exp": now + timedelta(minutes=10),
        },
        key,
        algorithm="RS256",
        headers={"kid": key_id(key.public_key())},
    )


@pytest.fixture(scope="session")
def signing_key():
    """The private key the target trusts, or None when we hold none."""
    if not SIGNING_KEY.exists():
        return None
    return serialization.load_pem_private_key(SIGNING_KEY.read_bytes(), password=None)


@pytest.fixture(scope="session")
def admin_token(signing_key) -> str:
    supplied = os.environ.get("FDS_TOKEN")
    if supplied:
        return supplied
    if signing_key is None:
        pytest.skip(
            f"no token: set FDS_TOKEN, or FDS_SIGNING_KEY to a key the target "
            f"trusts (looked for {SIGNING_KEY})"
        )
    return sign(signing_key, roles=["fds-admin"])


@pytest.fixture(scope="session")
def admin_headers(admin_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {admin_token}",
        "Content-Type": "application/json",
    }


@pytest.fixture(scope="session")
def http_client() -> Generator[httpx.Client, None, None]:
    with httpx.Client(timeout=30.0) as client:
        yield client


@pytest.fixture(scope="session")
def ui_url(http_client: httpx.Client) -> str:
    """The address the UI serves, which is the one the catalogue is named under."""
    catalogue = http_client.get(
        f"{FDS_URL}/catalog", headers={"Accept": "application/ld+json"}
    )
    assert catalogue.status_code == 200, catalogue.text
    parsed = urlsplit(catalogue.json()["@id"])
    return f"{parsed.scheme}://{parsed.netloc}"


@pytest.fixture
def facility(http_client: httpx.Client, admin_headers: dict[str, str]):
    """A facility that exists only for one test, removed afterwards.

    Named uniquely so a failed run cannot collide with the next one, and so
    these tests are safe to point at a deployment holding real data.
    """
    created: list[str] = []

    def make(access_level: str = "public") -> dict:
        name = f"smoke-{uuid.uuid4().hex[:10]}"
        response = http_client.post(
            f"{FDS_URL}/facilities/",
            headers=admin_headers,
            json={
                "name": name,
                "description": "created by the end-to-end suite",
                "type": "tokamak",
                "access_level": access_level,
            },
        )
        assert response.status_code == 201, response.text
        created.append(name)
        return response.json()

    yield make

    for name in created:
        _remove_facility(http_client, admin_headers, name)


def _remove_facility(
    http_client: httpx.Client, admin_headers: dict[str, str], name: str
) -> None:
    """Empty a facility, then delete it, checking every step.

    A facility holding experiments cannot be deleted, by design. Cleanup that ignored
    its own failures is how that came to be a 500 nobody noticed, so each
    response is asserted and every run leaves the catalogue as it found it.
    """
    experiments = http_client.get(
        f"{FDS_URL}/facilities/{name}/experiments", headers=admin_headers
    )
    if experiments.status_code == 404:
        return  # the test deleted it itself, which is the thing it was testing
    assert experiments.status_code == 200, experiments.text

    for experiment in experiments.json():
        base = f"{FDS_URL}/facilities/{name}/experiments/{experiment['id']}"
        _remove_all(http_client, admin_headers, f"{base}/collections", "collections")
        _remove_all(http_client, admin_headers, f"{base}/datasets", "datasets")

        removed = http_client.delete(base, headers=admin_headers)
        assert removed.status_code == 204, removed.text

    removed = http_client.delete(f"{FDS_URL}/facilities/{name}", headers=admin_headers)
    assert removed.status_code in (204, 404), removed.text


def _remove_all(
    http_client: httpx.Client, admin_headers: dict[str, str], listing: str, kind: str
) -> None:
    """Delete everything the listing holds, in whatever order succeeds.

    A dataset another one derives from refuses to go first, and the listing does
    not say which those are, so sweep until a pass removes nothing.
    """
    listed = http_client.get(listing, headers=admin_headers)
    assert listed.status_code == 200, listed.text
    remaining = {item["id"] for item in listed.json()}

    while remaining:
        removed_this_pass = set()
        for item_id in sorted(remaining):
            response = http_client.delete(
                f"{FDS_URL}/{kind}/{item_id}", headers=admin_headers
            )
            if response.status_code in (204, 404):
                removed_this_pass.add(item_id)
        assert removed_this_pass, f"could not remove {kind} {sorted(remaining)}"
        remaining -= removed_this_pass
