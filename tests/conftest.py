import io
import json
import logging
import os
import threading
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from fds.auth.security import (
    AuthenticatedUser,
    get_token_claims,
)
from fds.core.config import TrustedIdP, config
from fds.core.db import get_session, make_engine
from fds.core.logging import setup_logging
from fds.main import app


@pytest.fixture(scope="session")
def database_url() -> Generator[str, None, None]:
    """A PostgreSQL database for the test run.

    FDS_TEST_DB_URL points at one you are already running, which is what CI and
    anyone with the compose stack up will use. Otherwise a container is started
    for the session and thrown away afterwards.
    """
    supplied = os.environ.get("FDS_TEST_DB_URL")
    if supplied:
        yield supplied
        return

    try:
        from testcontainers.postgres import PostgresContainer
    except ImportError:  # pragma: no cover - depends on the environment
        pytest.skip(
            "no test database: set FDS_TEST_DB_URL, or install the dev "
            "dependencies so a container can be started"
        )

    with PostgresContainer("postgres:17", driver="psycopg") as postgres:
        yield postgres.get_connection_url()


@pytest.fixture(scope="session")
def engine(database_url: str):
    """One engine per run, with the schema built by the committed migrations.

    Building it with Alembic rather than `create_all` means every run also
    proves the migrations produce the schema the models expect.
    """
    alembic_config = AlembicConfig(
        toml_file=str(Path(__file__).parent.parent / "pyproject.toml")
    )
    alembic_config.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(alembic_config, "head")

    engine = make_engine(database_url)
    yield engine
    engine.dispose()


@pytest.fixture(name="session")
def session_fixture(engine) -> Generator[Session, None, None]:
    """A session whose writes are discarded when the test ends.

    Each test runs inside a transaction that is rolled back, so the database is
    built once for the run rather than once per test. `create_savepoint` means
    the service layer's own commits release a savepoint instead of committing,
    so nothing escapes into the next test.
    """
    connection = engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")

    yield session

    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture(name="test_client")
def client_fixture(session: Session) -> Generator[TestClient, None, None]:
    # Every request shares this one session. The MCP server's tools make several
    # requests to the app at once, so each request waits for the session until
    # the one before it has finished with it.
    lock = threading.Lock()

    def get_session_override():
        with lock:
            yield session

    app.dependency_overrides[get_session] = get_session_override
    client = TestClient(app)
    yield client
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture(name="admin_user")
def admin_user_fixture() -> AuthenticatedUser:
    return AuthenticatedUser(id="admin", roles=("fds-admin",))


@pytest.fixture(name="mast_writer")
def mast_writer_fixture() -> AuthenticatedUser:
    """A user holding ``mast-write``, which writes a Facility that lists it."""
    return AuthenticatedUser(id="mast-writer", roles=("mast-write",))


@pytest.fixture
def admin_user_token() -> Generator[dict[str, str], None, None]:
    """
    Fixture to override the get_token_claims dependency to return claims
    for an admin user.
    """
    claims = {
        "sub": "test-admin-user",
        "scp": "fds-admin",
        "iss": "https://test-idp.com",
    }
    app.dependency_overrides[get_token_claims] = lambda: claims
    yield {"Authorization": "Bearer fake-admin-token"}
    app.dependency_overrides.pop(get_token_claims, None)


@pytest.fixture
def non_admin_user_token() -> Generator[dict[str, str], None, None]:
    """
    Fixture to override the get_token_claims dependency to return claims
    for a non-admin user.
    """
    claims = {
        "sub": "test-non-admin-user",
        "scp": "some-other-scope",
        "iss": "https://test-idp.com",
    }
    app.dependency_overrides[get_token_claims] = lambda: claims
    yield {"Authorization": "Bearer fake-non-admin-token"}
    app.dependency_overrides.pop(get_token_claims, None)


@pytest.fixture
def mast_writer_token() -> Generator[dict[str, str], None, None]:
    """
    Fixture to override get_token_claims to return claims for a user holding
    ``mast-write``.
    """
    claims = {
        "sub": "test-mast-writer",
        "scp": "mast-write",
        "iss": "https://test-idp.com",
    }
    app.dependency_overrides[get_token_claims] = lambda: claims
    yield {"Authorization": "Bearer fake-mast-writer-token"}
    app.dependency_overrides.pop(get_token_claims, None)


@pytest.fixture
def jet_writer_token() -> Generator[dict[str, str], None, None]:
    """
    Fixture to override get_token_claims to return claims for a user holding
    ``jet-write``.
    """
    claims = {
        "sub": "test-jet-writer",
        "scp": "jet-write",
        "iss": "https://test-idp.com",
    }
    app.dependency_overrides[get_token_claims] = lambda: claims
    yield {"Authorization": "Bearer fake-jet-writer-token"}
    app.dependency_overrides.pop(get_token_claims, None)


@pytest.fixture(autouse=True)
def mock_config(monkeypatch):
    monkeypatch.setattr(config, "OIDC_AUDIENCE", "test-audience")

    # Initialize TRUSTED_IDPS with a default test IdP that allows all scopes
    # This ensures existing tests (which don't care about IdP) pass by default.
    default_test_idp = TrustedIdP(issuer="https://test-idp.com", allowed_roles=["*"])
    monkeypatch.setattr(config, "TRUSTED_IDPS", [default_test_idp])


@pytest.fixture
def idp_config(monkeypatch):
    """Configure TRUSTED_IDPS with a single named issuer for policy tests."""
    monkeypatch.setattr(
        config,
        "TRUSTED_IDPS",
        [TrustedIdP(issuer="https://idp-a.example.com", allowed_roles=["*"])],
    )


@pytest.fixture
def two_idp_config(monkeypatch):
    """Configure TRUSTED_IDPS with two named issuers for policy tests."""
    monkeypatch.setattr(
        config,
        "TRUSTED_IDPS",
        [
            TrustedIdP(issuer="https://idp-a.example.com", allowed_roles=["*"]),
            TrustedIdP(issuer="https://idp-b.example.com", allowed_roles=["*"]),
        ],
    )


@pytest.fixture
def mock_jwks_client(mocker):
    """Global mock for JWKS Client"""
    client = mocker.AsyncMock()
    client.get_signing_key.return_value = "mock_public_key"
    return client


@pytest.fixture
def mock_jwt_decode(mocker):
    """Global mock for jwt.decode"""
    return mocker.patch("fds.auth.security.jwt.decode")


@pytest.fixture
def mock_credential_provider(mocker):
    # One provider for every backend and endpoint, vending nothing until a test says what.
    mock_prov = mocker.Mock()
    mock_prov.generate_credentials.return_value = {}
    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_prov,
    )
    return mock_prov


@pytest.fixture
def log_lines(monkeypatch):
    """Capture the process's real log output, as parsed JSON lines."""
    monkeypatch.setattr(config, "LOG_FORMAT", "json")
    setup_logging()

    stream = io.StringIO()
    for name in ("", "uvicorn", "uvicorn.error"):
        for handler in logging.getLogger(name).handlers:
            if isinstance(handler, logging.StreamHandler):
                handler.setStream(stream)

    def read() -> list[dict]:
        written = stream.getvalue()
        stream.seek(0)
        stream.truncate()
        return [
            json.loads(line) for line in written.splitlines() if line.startswith("{")
        ]

    yield read

    monkeypatch.undo()
    setup_logging()


def request_line(lines: list[dict]) -> dict:
    """The audit trail's one line for the request, among ``lines``."""
    (line,) = [
        entry
        for entry in lines
        if entry.get("logger") == "fds.audit" and entry["event"] == "request"
    ]
    return line


def changes(lines: list[dict]) -> list[dict]:
    """The audit trail's lines among ``lines`` for records created, changed or
    deleted. FDS writes one for each once it is saved."""
    return [
        line
        for line in lines
        if line.get("logger") == "fds.audit" and "operation" in line
    ]


def resource(document: dict) -> dict:
    """The resource node of a served JSON-LD document, without FDS's record of it."""
    return next(
        node for node in document["@graph"] if node["@type"] != "dcat:CatalogRecord"
    )


def record(document: dict) -> dict:
    """FDS's ``dcat:CatalogRecord`` for the resource a document describes."""
    return next(
        node for node in document["@graph"] if node["@type"] == "dcat:CatalogRecord"
    )


@contextmanager
def statements(session: Session) -> Iterator[list[str]]:
    """The SQL statements ``session`` issues inside the block.

    Savepoints are left out: they are this suite's rollback, not the request's.
    """
    issued: list[str] = []

    def collect(conn, cursor, statement, *args):
        if not statement.startswith(("SAVEPOINT", "RELEASE SAVEPOINT")):
            issued.append(statement)

    bind = session.get_bind()
    event.listen(bind, "before_cursor_execute", collect)
    try:
        yield issued
    finally:
        event.remove(bind, "before_cursor_execute", collect)
