from datetime import datetime

import pytest
from sqlmodel import Session, select

from fds.core.config import AzureStorageProvider, S3StorageProvider
from fds.core.storage.azure_provider import AzureCredentialProvider
from fds.core.storage.s3_provider import S3CredentialProvider
from fds.models.dataset import Dataset
from fds.models.distribution import Distribution
from fds.models.experiment import Experiment
from fds.models.facility import Facility
from fds.models.file_access import AzureCredentials, CredentialRequest, S3Credentials
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.models.policy import AccessLevel
from fds.models.storage_options import (
    FsspecS3StorageOptions,
    IcechunkS3StorageOptions,
    StorageLocation,
    StorageOptionsType,
)
from fds.services.file_access_service import FileAccessService, ResolvedDistribution


@pytest.fixture
def access_service(session: Session):
    return FileAccessService(session=session)


def test_access_public_anonymous(access_service):
    """Public datasets should be accessible to anonymous users."""
    dataset = Dataset(name="pub", level=1, access_level=AccessLevel.PUBLIC)
    assert access_service._check_download_permission(ANONYMOUS_USER, dataset) is True


def test_access_public_authenticated(access_service):
    """Public datasets should be accessible to authenticated users."""
    user = AuthenticatedUser(id="u1", roles=())
    dataset = Dataset(name="pub", level=1, access_level=AccessLevel.PUBLIC)
    assert access_service._check_download_permission(user, dataset) is True


def test_access_required_role_allowed(access_service):
    """Dataset with read_roles should be accessible to user having all listed roles."""
    user = AuthenticatedUser(id="u1", roles=("special:access",))
    dataset = Dataset(
        name="team-only",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=["special:access"],
    )
    assert access_service._check_download_permission(user, dataset) is True


def test_access_required_role_denied(access_service):
    """Dataset with read_roles should be DENIED to user lacking any listed role."""
    user = AuthenticatedUser(id="u1", roles=("wrong:role",))
    dataset = Dataset(
        name="team-only",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=["special:access"],
    )
    assert access_service._check_download_permission(user, dataset) is False


def test_access_read_role_not_held(access_service):
    """A role the dataset does not list lets nobody in."""
    user = AuthenticatedUser(id="u1", roles=("mast-read",))
    dataset = Dataset(
        name="override",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=["special:top-secret"],
        facility_name="mast",
    )

    assert access_service._check_download_permission(user, dataset) is False


def test_access_any_one_read_role(access_service):
    user = AuthenticatedUser(id="u1", roles=("jet-collab",))
    dataset = Dataset(
        name="shared",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=["mast-read", "jet-collab"],
        facility_name="mast",
    )

    assert access_service._check_download_permission(user, dataset) is True


def test_access_write_role_reads_too(access_service):
    user = AuthenticatedUser(id="u1", roles=("mast-write",))
    dataset = Dataset(
        name="written",
        level=1,
        access_level=AccessLevel.EMBARGOED,
        read_roles=["mast-read"],
        write_roles=["mast-write"],
        facility_name="mast",
    )

    assert access_service._check_download_permission(user, dataset) is True


def test_access_global_admin_passes_read_roles(access_service):
    user = AuthenticatedUser(id="admin", roles=("fds-admin",))
    dataset = Dataset(
        name="team-only",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=["special:top-secret"],
        facility_name="mast",
    )

    assert access_service._check_download_permission(user, dataset) is True


def test_access_empty_read_roles_lets_in_anyone_signed_in(access_service):
    user = AuthenticatedUser(id="u1", roles=())
    dataset = Dataset(
        name="auth-only",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        read_roles=[],
        facility_name="mast",
        experiment_id="123",
    )

    assert access_service._check_download_permission(user, dataset) is True


def test_access_no_lists_lets_in_only_fds_admin(access_service):
    user = AuthenticatedUser(id="u1", roles=("mast-read",))
    dataset = Dataset(
        name="unlisted",
        level=1,
        access_level=AccessLevel.RESTRICTED,
        facility_name="mast",
        experiment_id="123",
    )

    assert access_service._check_download_permission(user, dataset) is False


def test_fail_fast_malformed_url(access_service):
    """FileAccessService should propagate exceptions for malformed URLs (Fail Fast), not swallow them."""
    with pytest.raises(ValueError, match="Invalid IPv6 URL"):
        access_service._group_by_endpoint(
            [ResolvedDistribution("s3://[bad/key", None, None, None)]
        )


def test_polyglot_routing_s3(session, access_service, mock_credential_provider):
    user = AuthenticatedUser(id="user", roles=())

    # 1. Setup DB with S3 dataset
    ds1 = Dataset(name="ds1", level=1, access_level=AccessLevel.PUBLIC)
    session.add(ds1)
    session.flush()
    assert ds1.id is not None
    session.add(
        Distribution(
            dataset_id=ds1.id, url="s3://bucket/ds1", default_distribution=True
        )
    )
    session.commit()

    fake_cred = S3Credentials(
        access_key_id="k",
        secret_access_key="s",
        session_token="t",
        expiration=datetime.fromisoformat("2099-01-01T00:00:00+00:00"),
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/ds1": fake_cred
    }

    # 2. Call Service
    req = CredentialRequest(data_urls=["s3://bucket/ds1"])
    result = access_service.generate_session_credentials(user, req)

    # 3. Verify Routing
    mock_credential_provider.generate_credentials.assert_called_once()
    args = mock_credential_provider.generate_credentials.call_args
    assert "s3://bucket/ds1" in args[0][0]

    # Verify the URL is mapped to a credential in the manifest
    assert "s3://bucket/ds1" in result.resource_map


def test_providers_sharing_an_endpoint_each_get_their_own_urls(
    session, access_service, mocker
):
    """AWS S3 and Azure both leave ``endpoint_url`` unset, so the URL's scheme
    has to pick between them, whichever is listed first."""
    mocker.patch(
        "fds.core.storage.providers.config.STORAGE_PROVIDERS",
        [
            S3StorageProvider(endpoint_url=None, region="r", sts_role_arn="arn:test"),
            AzureStorageProvider(storage_account="acct"),
        ],
    )

    def vend(credential):
        def generate(_provider, urls, _session_name):
            return dict.fromkeys(urls, credential)

        return generate

    mocker.patch.object(
        S3CredentialProvider, "generate_credentials", vend(_fake_s3_credentials())
    )
    mocker.patch.object(
        AzureCredentialProvider,
        "generate_credentials",
        vend(AzureCredentials(account_name="acct", sas_token="sas")),
    )
    _public_dataset_with_distribution(session, url="s3://bucket/a")
    _public_dataset_with_distribution(session, url="az://container/b")

    manifest = access_service.generate_session_credentials(
        AuthenticatedUser(id="user", roles=()),
        CredentialRequest(data_urls=["s3://bucket/a", "az://container/b"]),
    )

    assert isinstance(manifest.resource_map["s3://bucket/a"], S3Credentials)
    assert isinstance(manifest.resource_map["az://container/b"], AzureCredentials)


def test_empty_request_returns_empty(access_service, mock_credential_provider):
    user = AuthenticatedUser(id="admin", roles=("fds-admin",))

    # Act
    result = access_service.generate_session_credentials(user, CredentialRequest())

    # Assert
    # Empty request should return empty manifest, not wildcard
    assert len(result.resource_map) == 0
    assert mock_credential_provider.generate_credentials.call_count == 0


def test_s3_provider_policy():
    """Single-object URLs must grant both the exact-object ARN (for NetCDF /
    blob GetObject) and the prefix ARN with ``/*`` (for Zarr / IceChunk store
    contents). See ``S3CredentialProvider._to_arns``.
    """
    pytest.importorskip("boto3")
    provider = S3CredentialProvider(
        S3StorageProvider(
            endpoint_url=None, region="us-east-1", sts_role_arn="arn:test"
        )
    )

    pol = provider._construct_policy([StorageLocation("s3", "b", "k")])
    assert "arn:aws:s3:::b/k" in pol
    assert "arn:aws:s3:::b/k/*" in pol


def test_s3_provider_policy_wildcard_url():
    """URLs already ending in ``*`` are preserved as-is — no double-suffix."""
    pytest.importorskip("boto3")
    provider = S3CredentialProvider(
        S3StorageProvider(
            endpoint_url=None, region="us-east-1", sts_role_arn="arn:test"
        )
    )

    pol = provider._construct_policy([StorageLocation("s3", "b", "prefix/*")])
    assert "arn:aws:s3:::b/prefix/*" in pol
    assert "arn:aws:s3:::b/prefix/*/*" not in pol


def test_generate_session_credentials_integration(session, admin_user, mocker):
    """
    Integration test using in-memory DB to verify:
    1. Query filtering works (experiment_id matching).
    2. Manifest generation works.
    """
    # 1. Setup Data
    # 1. Setup Data
    facility = Facility(name="test-facility", type="tokamak")
    session.add(facility)
    session.commit()
    session.refresh(facility)

    # Identify Experiment ID
    experiment_id = "12345"
    # Create Experiment (AccessLevel.PUBLIC for simplicity)
    experiment = Experiment(
        id=experiment_id, facility_name=facility.name, access_level=AccessLevel.PUBLIC
    )
    session.add(experiment)
    session.commit()

    # Create 5 Datasets for this experiment
    for i in range(5):
        ds = Dataset(
            name=f"signal_{i:02d}",
            level=1,
            experiment_id=experiment_id,
            facility_name=facility.name,
            access_level=AccessLevel.PUBLIC,
        )
        session.add(ds)
        session.flush()
        assert ds.id is not None
        session.add(
            Distribution(
                dataset_id=ds.id,
                url=f"s3://fds-data/shots/{experiment_id}/signals/signal_{i:02d}",
                media_type="application/x-zarr",
                default_distribution=True,
            )
        )

    # Create 1 Dataset for a DIFFERENT experiment (noise)
    other_experiment_id = "999"
    other_experiment = Experiment(
        id=other_experiment_id,
        facility_name=facility.name,
        access_level=AccessLevel.PUBLIC,
    )
    session.add(other_experiment)
    ds_noise = Dataset(
        name="noise",
        level=1,
        experiment_id=other_experiment_id,
        facility_name=facility.name,
        access_level=AccessLevel.PUBLIC,
    )
    session.add(ds_noise)
    session.flush()
    assert ds_noise.id is not None
    session.add(
        Distribution(
            dataset_id=ds_noise.id,
            url="s3://fds-data/shots/999/noise",
            default_distribution=True,
        )
    )

    session.commit()

    # Verify data is in DB
    # Using Select instead of Query
    assert len(session.exec(select(Dataset)).all()) == 6

    # 2. Setup Service
    service = FileAccessService(session=session)
    request = CredentialRequest(experiment_id=experiment_id)

    # 3. Mock Provider to avoid calling AWS STS
    # We patch at the module level where FileAccessService imports it
    fake_cred = S3Credentials(
        access_key_id="fake",
        secret_access_key="fake",
        session_token="fake",
        expiration=datetime.fromisoformat("2099-01-01T00:00:00+00:00"),
    )
    mock_provider = mocker.MagicMock()
    mock_provider.generate_credentials.side_effect = lambda urls, name: dict.fromkeys(
        urls, fake_cred
    )

    # Replace the provider interaction
    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_provider,
    )

    # 4. Execute
    manifest = service.generate_session_credentials(admin_user, request)

    # 5. Assertions
    # Should have found 5 datasets
    assert len(manifest.resource_map) == 5, (
        "Should return 5 datasets matching experiment_id 12345"
    )

    # Should NOT include the noise dataset
    assert "s3://fds-data/shots/999/noise" not in manifest.resource_map

    # Check provider was called with correct URLs - we can use any call_args
    assert mock_provider.generate_credentials.call_count >= 1


# --- storage_options parity with the single-dataset path ---------------------


def _public_dataset_with_distribution(session, **distribution_kwargs) -> None:
    """Register one public dataset whose distribution carries the given fields."""
    ds = Dataset(
        name=distribution_kwargs["url"].rsplit("/", 1)[-1],
        level=1,
        access_level=AccessLevel.PUBLIC,
    )
    session.add(ds)
    session.flush()
    assert ds.id is not None
    session.add(
        Distribution(dataset_id=ds.id, default_distribution=True, **distribution_kwargs)
    )
    session.commit()


def _fake_s3_credentials(endpoint_url: str | None = None, region: str | None = None):
    return S3Credentials(
        access_key_id="k",
        secret_access_key="s",
        session_token="t",
        expiration=datetime.fromisoformat("2099-01-01T00:00:00+00:00"),
        endpoint_url=endpoint_url,
        region=region,
    )


def test_storage_options_absent_unless_asked(
    session, access_service, mock_credential_provider
):
    """The default response is unchanged: the raw credential and nothing more."""
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/plain",
        storage_options_type=StorageOptionsType.FSSPEC_S3,
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/plain": _fake_s3_credentials()
    }

    manifest = access_service.generate_session_credentials(
        user, CredentialRequest(data_urls=["s3://bucket/plain"])
    )

    assert manifest.resource_map["s3://bucket/plain"].storage_options is None


def test_storage_options_fsspec_shape(
    session, access_service, mock_credential_provider
):
    """An fsspec distribution renders s3fs kwargs, splat-ready for xarray."""
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/zarr",
        endpoint_url="https://s3.example.org",
        storage_options_type=StorageOptionsType.FSSPEC_S3,
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/zarr": _fake_s3_credentials(endpoint_url="https://s3.example.org")
    }

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(data_urls=["s3://bucket/zarr"]),
        include_storage_options=True,
    )

    entry = manifest.resource_map["s3://bucket/zarr"]
    assert entry.storage_options is not None
    dumped = entry.storage_options.model_dump(exclude_none=True)
    assert dumped == {
        "key": "k",
        "secret": "s",
        "token": "t",
        "client_kwargs": {"endpoint_url": "https://s3.example.org"},
    }
    # The raw credential is still there for callers that want it.
    assert entry.access_key_id == "k"


def test_storage_options_icechunk_fills_endpoint_defaults(
    session, access_service, mock_credential_provider
):
    """A non-AWS plain-http endpoint gets force_path_style and allow_http.

    These are properties of the endpoint rather than of the credential, so a
    hand-written mapping misses them; omitting force_path_style against an
    S3-compatible store gives a connection that resolves but finds no bucket.
    """
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/store",
        endpoint_url="http://s3.echo.example.ac.uk",
        media_type="application/vnd.icechunk+zarr",
        storage_options_type=StorageOptionsType.ICECHUNK_S3,
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/store": _fake_s3_credentials(
            endpoint_url="http://s3.echo.example.ac.uk"
        )
    }

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(data_urls=["s3://bucket/store"]),
        include_storage_options=True,
    )

    options = manifest.resource_map["s3://bucket/store"].storage_options
    assert options is not None
    dumped = options.model_dump(exclude_none=True)
    assert dumped["allow_http"] is True
    assert dumped["force_path_style"] is True
    assert dumped["access_key_id"] == "k"
    # bucket/prefix stay the caller's choice.
    assert "bucket" not in dumped


def test_storage_options_are_per_url_not_shared(
    session, access_service, mock_credential_provider
):
    """Two URLs on one credential render their own shapes.

    The S3 provider returns a single credential object for every URL, so
    rendering has to copy rather than mutate.
    """
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/as-fsspec",
        endpoint_url="https://s3.example.org",
        storage_options_type=StorageOptionsType.FSSPEC_S3,
    )
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/as-icechunk",
        endpoint_url="https://s3.example.org",
        storage_options_type=StorageOptionsType.ICECHUNK_S3,
    )
    shared = _fake_s3_credentials(endpoint_url="https://s3.example.org")
    mock_credential_provider.generate_credentials.return_value = dict.fromkeys(
        ["s3://bucket/as-fsspec", "s3://bucket/as-icechunk"], shared
    )

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(
            data_urls=["s3://bucket/as-fsspec", "s3://bucket/as-icechunk"]
        ),
        include_storage_options=True,
    )

    fsspec = manifest.resource_map["s3://bucket/as-fsspec"].storage_options
    icechunk = manifest.resource_map["s3://bucket/as-icechunk"].storage_options
    assert fsspec is not None and icechunk is not None
    assert isinstance(fsspec, FsspecS3StorageOptions)
    assert isinstance(icechunk, IcechunkS3StorageOptions)
    # The provider's own object is untouched.
    assert shared.storage_options is None


def test_storage_options_region_override_from_distribution(
    session, access_service, mock_credential_provider
):
    """A Distribution region overrides the provider's, as on the dataset path."""
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session,
        url="s3://bucket/regional",
        endpoint_url="https://s3.example.org",
        region="eu-west-2",
        storage_options_type=StorageOptionsType.FSSPEC_S3,
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/regional": _fake_s3_credentials(
            endpoint_url="https://s3.example.org", region="us-east-1"
        )
    }

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(data_urls=["s3://bucket/regional"]),
        include_storage_options=True,
    )

    options = manifest.resource_map["s3://bucket/regional"].storage_options
    assert options is not None
    assert options.model_dump()["client_kwargs"]["region_name"] == "eu-west-2"


def test_storage_options_skipped_when_distribution_opts_out(
    session, access_service, mock_credential_provider
):
    """A null storage_options_type is an opt-out, same as on the dataset path."""
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session, url="s3://bucket/opted-out", storage_options_type=None
    )
    mock_credential_provider.generate_credentials.return_value = {
        "s3://bucket/opted-out": _fake_s3_credentials()
    }

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(data_urls=["s3://bucket/opted-out"]),
        include_storage_options=True,
    )

    entry = manifest.resource_map["s3://bucket/opted-out"]
    assert entry.storage_options is None
    assert entry.access_key_id == "k"


def test_storage_options_azure_entry(session, access_service, mock_credential_provider):
    """Azure has one shape and no target type, so it renders regardless."""
    user = AuthenticatedUser(id="user", roles=())
    _public_dataset_with_distribution(
        session, url="az://container/blob", storage_options_type=None
    )
    mock_credential_provider.generate_credentials.return_value = {
        "az://container/blob": AzureCredentials(account_name="acct", sas_token="sas")
    }

    manifest = access_service.generate_session_credentials(
        user,
        CredentialRequest(data_urls=["az://container/blob"]),
        include_storage_options=True,
    )

    entry = manifest.resource_map["az://container/blob"]
    assert entry.storage_options is not None
    assert entry.storage_options.model_dump(exclude_none=True) == {
        "account_name": "acct",
        "sas_token": "sas",
    }
