from datetime import datetime

import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.core.config import AzureStorageProvider
from fds.models.dataset import DatasetCreate, DatasetUpdate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.file_access import (
    AzureCredentials,
    CredentialManifest,
    GCSCredentials,
    S3Credentials,
)
from fds.models.policy import AccessLevel
from fds.models.scope import FacilityScope
from fds.models.storage_options import (
    FsspecS3StorageOptions,
    IcechunkS3StorageOptions,
    StorageOptionsType,
)
from fds.services.dataset_service import DatasetService
from fds.services.exceptions import ForbiddenError, ResourceNotFoundError
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService


@pytest.fixture(name="facility_service")
def facility_service_fixture(session: Session) -> FacilityService:
    return FacilityService(session)


@pytest.fixture(name="experiment_service")
def experiment_service_fixture(session: Session) -> ExperimentService:
    return ExperimentService(session)


@pytest.fixture(name="dataset_service")
def dataset_service_fixture(session: Session) -> DatasetService:
    return DatasetService(session)


def test_create_dataset(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-101", facility_name="Test Facility"),
        user=admin_user,
    )
    assert experiment.id == "experiment-101"

    dataset_create = DatasetCreate(
        name="core_profiles",
        level=2,
        url="s3://test-bucket/shot-101/core_profiles.zarr",
        quality_flag="good",
        experiment_id=experiment.id,
        facility_name="Test Facility",
    )
    dataset = dataset_service.create(dataset_create, user=admin_user)

    assert dataset.id is not None
    assert dataset.name == "core_profiles"
    assert dataset.level == 2
    assert (
        dataset.distributions[0].url == "s3://test-bucket/shot-101/core_profiles.zarr"
    )
    assert dataset.quality_flag == "good"
    assert dataset.experiment_id == experiment.id


def test_create_dataset_for_nonexistent_experiment(
    dataset_service: DatasetService, admin_user: AuthenticatedUser
):
    facility_service = FacilityService(dataset_service.session)
    facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )

    dataset_create = DatasetCreate(
        name="nonexistent_data",
        level=1,
        url="s3://nonexistent",
        experiment_id="nonexistent-experiment",
        facility_name="Test Facility",
    )
    with pytest.raises(ResourceNotFoundError):
        dataset_service.create(dataset_create, user=admin_user)


def test_get_dataset(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-101", facility_name="Test Facility"),
        user=admin_user,
    )
    assert experiment.id == "experiment-101"

    created_dataset = dataset_service.create(
        DatasetCreate(
            name="mag_diag",
            level=1,
            url="s3://url",
            experiment_id=experiment.id,
            facility_name="Test Facility",
        ),
        user=admin_user,
    )

    retrieved_dataset = dataset_service.get(created_dataset.id)
    assert retrieved_dataset is not None
    assert retrieved_dataset.id == created_dataset.id
    assert retrieved_dataset.name == "mag_diag"


def test_get_dataset_not_found(dataset_service: DatasetService):
    retrieved_dataset = dataset_service.get(999)
    assert retrieved_dataset is None


def test_get_experiment_datasets_by_name(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="Facility Resolve", type="Test"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-resolve", facility_name="Facility Resolve"),
        user=admin_user,
    )

    dataset_service.create(
        DatasetCreate(
            name="resolved_dataset",
            level=1,
            url="s3://resolved",
            experiment_id="experiment-resolve",
            facility_name="Facility Resolve",
        ),
        user=admin_user,
    )

    results = dataset_service.get_datasets_for_experiment(
        "experiment-resolve",
        "Facility Resolve",
        user=admin_user,
        name="resolved_dataset",
    )

    assert len(results) == 1
    assert results[0].name == "resolved_dataset"


def test_get_datasets_by_absent_name_is_empty(
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    assert dataset_service.get_multi(admin_user, name="missing") == []


def test_get_datasets(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-101", facility_name="Test Facility"),
        user=admin_user,
    )
    assert experiment.id == "experiment-101"

    dataset_service.create(
        DatasetCreate(
            name="data1",
            level=1,
            url="url1",
            experiment_id=experiment.id,
            facility_name="Test Facility",
        ),
        user=admin_user,
    )
    dataset_service.create(
        DatasetCreate(
            name="data2",
            level=2,
            url="url2",
            experiment_id=experiment.id,
            facility_name="Test Facility",
        ),
        user=admin_user,
    )

    datasets = dataset_service.get_multi(user=admin_user)
    assert len(datasets) == 2


def test_get_datasets_for_experiment(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility1 = facility_service.create(
        FacilityCreate(name="Facility 1", type="Type A"), user=admin_user
    )
    assert facility1.id is not None
    experiment1 = experiment_service.create(
        ExperimentCreate(id="experiment-1", facility_name="Facility 1"), user=admin_user
    )
    assert experiment1.id == "experiment-1"

    facility2 = facility_service.create(
        FacilityCreate(name="Facility 2", type="Type B"), user=admin_user
    )
    assert facility2.id is not None
    experiment2 = experiment_service.create(
        ExperimentCreate(id="experiment-2", facility_name="Facility 2"), user=admin_user
    )
    assert experiment2.id == "experiment-2"

    dataset_service.create(
        DatasetCreate(
            name="experiment1_data1",
            level=1,
            url="url_s1_d1",
            experiment_id=experiment1.id,
            facility_name="Facility 1",
        ),
        user=admin_user,
    )
    dataset_service.create(
        DatasetCreate(
            name="experiment1_data2",
            level=2,
            url="url_s1_d2",
            experiment_id=experiment1.id,
            facility_name="Facility 1",
        ),
        user=admin_user,
    )
    dataset_service.create(
        DatasetCreate(
            name="experiment2_data1",
            level=1,
            url="url_s2_d1",
            experiment_id=experiment2.id,
            facility_name="Facility 2",
        ),
        user=admin_user,
    )

    datasets_experiment1 = dataset_service.get_datasets_for_experiment(
        experiment1.id, "Facility 1", user=admin_user
    )
    assert len(datasets_experiment1) == 2
    assert all(ds.experiment_id == experiment1.id for ds in datasets_experiment1)

    datasets_experiment2 = dataset_service.get_datasets_for_experiment(
        experiment2.id, "Facility 2", user=admin_user
    )
    assert len(datasets_experiment2) == 1
    assert all(ds.experiment_id == experiment2.id for ds in datasets_experiment2)


def test_get_datasets_for_facility_scopes(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="Facility X", type="Type X"), user=admin_user
    )
    facility_service.create(
        FacilityCreate(name="Facility Y", type="Type Y"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-1", facility_name="Facility X"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-2", facility_name="Facility Y"), user=admin_user
    )

    facility_ds = dataset_service.create(
        DatasetCreate(
            name="facility_data",
            level=1,
            url="url_facility",
            facility_name="Facility X",
        ),
        user=admin_user,
    )
    experiment_ds = dataset_service.create(
        DatasetCreate(
            name="experiment_data",
            level=1,
            url="url_experiment",
            facility_name="Facility X",
            experiment_id=experiment.id,
        ),
        user=admin_user,
    )
    # Another facility's experiment dataset must not leak into Facility X's listing.
    dataset_service.create(
        DatasetCreate(
            name="other_facility_data",
            level=1,
            url="url_other",
            facility_name="Facility Y",
            experiment_id="experiment-2",
        ),
        user=admin_user,
    )

    all_datasets = dataset_service.get_datasets_for_facility(
        "Facility X", user=admin_user
    )
    assert {ds.id for ds in all_datasets} == {facility_ds.id, experiment_ds.id}

    facility_only = dataset_service.get_datasets_for_facility(
        "Facility X", user=admin_user, scope=FacilityScope.FACILITY
    )
    assert [ds.id for ds in facility_only] == [facility_ds.id]
    assert facility_only[0].experiment_id is None

    experiment_only = dataset_service.get_datasets_for_facility(
        "Facility X", user=admin_user, scope=FacilityScope.EXPERIMENT
    )
    assert [ds.id for ds in experiment_only] == [experiment_ds.id]
    assert experiment_only[0].experiment_id == experiment.id


def test_get_datasets_for_facility_pages_without_repeats_or_gaps(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    """Paging a facility listing larger than one page must cover it exactly once."""
    facility_service.create(
        FacilityCreate(name="Facility P", type="Type P"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="experiment-p1", facility_name="Facility P"),
        user=admin_user,
    )

    expected = set()
    for i in range(25):
        # Alternate facility-level and experiment-level so both are spread across pages.
        dataset = dataset_service.create(
            DatasetCreate(
                name=f"paged_{i:02d}",
                level=1,
                url=f"url_paged_{i}",
                facility_name="Facility P",
                experiment_id="experiment-p1" if i % 2 else None,
            ),
            user=admin_user,
        )
        expected.add(dataset.id)

    page_size = 10
    seen = []
    for offset in range(0, 30, page_size):
        page = dataset_service.get_datasets_for_facility(
            "Facility P", user=admin_user, offset=offset, limit=page_size
        )
        seen.extend(ds.id for ds in page)

    assert len(seen) == len(set(seen))
    assert set(seen) == expected


def test_create_global_dataset(
    dataset_service: DatasetService, admin_user: AuthenticatedUser
):
    dataset_create = DatasetCreate(
        name="reference_cross_sections", level=1, url="s3://global/xsec"
    )
    dataset = dataset_service.create(dataset_create, user=admin_user)
    assert dataset.facility_name is None
    assert dataset.experiment_id is None
    assert dataset.name == "reference_cross_sections"


def test_create_facility_dataset(
    facility_service: FacilityService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="NSTX", type="Spherical"), user=admin_user
    )
    dataset_create = DatasetCreate(
        name="machine_config", level=1, url="s3://nstx/config", facility_name="NSTX"
    )
    dataset = dataset_service.create(dataset_create, user=admin_user)
    assert dataset.facility_name == "nstx"
    assert dataset.experiment_id is None


def test_create_dataset_unauthorized_global(dataset_service: DatasetService):
    regular_user = AuthenticatedUser(id="user", roles=())
    dataset_create = DatasetCreate(name="global", level=1, url="url")
    with pytest.raises(ForbiddenError):
        dataset_service.create(dataset_create, user=regular_user)


def test_create_dataset_unauthorized_facility(
    facility_service: FacilityService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(FacilityCreate(name="JET", type="Tokamak"), user=admin_user)
    regular_user = AuthenticatedUser(id="user", roles=("mast-write",))
    dataset_create = DatasetCreate(
        name="jet_data", level=1, url="url", facility_name="JET"
    )
    with pytest.raises(ForbiddenError):
        dataset_service.create(dataset_create, user=regular_user)


def test_create_dataset_context_mismatch(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility_service.create(
        FacilityCreate(name="MAST", type="Spherical"), user=admin_user
    )
    facility_service.create(FacilityCreate(name="JET", type="Tokamak"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(id="mast-experiment", facility_name="MAST"), user=admin_user
    )

    dataset_create = DatasetCreate(
        name="bad_context",
        level=1,
        url="url",
        experiment_id=experiment.id,
        facility_name="JET",
    )
    with pytest.raises(ResourceNotFoundError):
        dataset_service.create(dataset_create, user=admin_user)


def test_update_dataset(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-101", facility_name="Test Facility"),
        user=admin_user,
    )
    assert experiment.id == "experiment-101"

    created_dataset = dataset_service.create(
        DatasetCreate(
            name="old_name",
            level=1,
            url="old_url",
            experiment_id=experiment.id,
            quality_flag="good",
            facility_name="Test Facility",
        ),
        user=admin_user,
    )
    assert created_dataset.id is not None
    assert created_dataset.quality_flag == "good"

    dataset_update = DatasetUpdate(name="new_name", level=2, quality_flag="bad")
    updated_dataset = dataset_service.update(
        id=created_dataset.id, obj_in=dataset_update, user=admin_user
    )

    assert updated_dataset.name == "new_name"
    assert updated_dataset.level == 2
    assert updated_dataset.quality_flag == "bad"
    assert updated_dataset.distributions[0].url == "old_url"  # Should remain unchanged


@pytest.mark.parametrize(
    ("experiment_id", "update"),
    [
        (None, {"facility_name": None}),
        ("s1", {"experiment_id": None}),
        ("s1", {"facility_name": None, "experiment_id": None}),
    ],
)
def test_update_dataset_cannot_clear_context(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    experiment_id: str | None,
    update: dict,
):
    """Sending null for facility_name or experiment_id is a move, and is refused."""
    facility_service.create(FacilityCreate(name="DEV", type="Tokamak"), user=admin_user)
    experiment_service.create(
        ExperimentCreate(id="s1", facility_name="DEV"), user=admin_user
    )
    dataset = dataset_service.create(
        DatasetCreate(
            name="ds",
            level=1,
            url="url",
            facility_name="DEV",
            experiment_id=experiment_id,
        ),
        user=admin_user,
    )
    assert dataset.id is not None
    with pytest.raises(ForbiddenError):
        dataset_service.update(
            id=dataset.id, obj_in=DatasetUpdate(**update), user=admin_user
        )
    stored = dataset_service.get(dataset.id)
    assert stored is not None
    assert (stored.facility_name, stored.experiment_id) == ("dev", experiment_id)


@pytest.mark.parametrize(
    ("facility_name", "experiment_id"), [(None, None), ("DEV", None), ("DEV", "s1")]
)
def test_update_dataset_accepts_its_current_context(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    facility_name: str | None,
    experiment_id: str | None,
):
    """Re-sending the current context, nulls included, is not a move."""
    facility_service.create(FacilityCreate(name="DEV", type="Tokamak"), user=admin_user)
    experiment_service.create(
        ExperimentCreate(id="s1", facility_name="DEV"), user=admin_user
    )
    dataset = dataset_service.create(
        DatasetCreate(
            name="ds",
            level=1,
            url="url",
            facility_name=facility_name,
            experiment_id=experiment_id,
        ),
        user=admin_user,
    )
    assert dataset.id is not None
    updated = dataset_service.update(
        id=dataset.id,
        obj_in=DatasetUpdate(
            facility_name=facility_name, experiment_id=experiment_id, title="T"
        ),
        user=admin_user,
    )
    assert updated.title == "T"


def test_delete_dataset(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    facility = facility_service.create(
        FacilityCreate(name="Test Facility", type="Test"), user=admin_user
    )
    assert facility.id is not None

    experiment = experiment_service.create(
        ExperimentCreate(id="experiment-101", facility_name="Test Facility"),
        user=admin_user,
    )
    assert experiment.id == "experiment-101"

    dataset_to_delete = dataset_service.create(
        DatasetCreate(
            name="to_delete",
            level=1,
            url="url_del",
            experiment_id=experiment.id,
            facility_name="Test Facility",
        ),
        user=admin_user,
    )
    assert dataset_to_delete.id is not None

    dataset_service.delete(dataset_to_delete.id, user=admin_user)

    retrieved_dataset = dataset_service.get(dataset_to_delete.id)
    assert retrieved_dataset is None


def test_delete_dataset_not_found(
    dataset_service: DatasetService, admin_user: AuthenticatedUser
):
    with pytest.raises(ResourceNotFoundError):
        dataset_service.delete(999, user=admin_user)


def test_enrich_with_storage_options_s3(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """
    Verifies that datasets with an S3 storage protocol (`s3://`) successfully
    retrieve temporary STS credentials via `FileAccessService` and map them
    into the FSSpec `storage_options` dictionary required by Xarray/Zarr.
    """
    # Setup Data
    facility_service.create(
        FacilityCreate(name="enrich-dev1", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-1", facility_name="enrich-dev1"), user=admin_user
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_s3",
            level=1,
            url="s3://b/k1",
            experiment_id=experiment.id,
            facility_name="enrich-dev1",
        ),
        user=admin_user,
    )

    mock_provider = mocker.MagicMock()
    mock_provider.generate_credentials.return_value = {
        "s3://b/k1": S3Credentials(
            access_key_id="mock_key",
            secret_access_key="mock_secret",
            session_token="mock_token",
            expiration=datetime.fromisoformat("2026-01-01T00:00:00+00:00"),
        )
    }

    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_provider,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-dev1", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    opts = enriched[0].storage_options
    assert isinstance(opts, FsspecS3StorageOptions)
    assert opts.key == "mock_key"
    assert opts.secret == "mock_secret"
    assert opts.token == "mock_token"


@pytest.mark.parametrize(
    ("url", "credential", "expected"),
    [
        (
            "az://container/blob",
            AzureCredentials(account_name="acct", sas_token="sas"),
            {"account_name": "acct", "sas_token": "sas"},
        ),
        (
            "gs://bucket/blob",
            GCSCredentials(token="ya29.token"),
            {"token": "ya29.token"},
        ),
    ],
)
def test_enrich_with_storage_options_azure_and_gcs(
    url: str,
    credential: AzureCredentials | GCSCredentials,
    expected: dict,
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """Azure and GCS datasets get the storage_options the bulk path returns.

    Their distributions have no ``storage_options_type``, which only chooses
    between S3 libraries, so its absence must not read as an opt-out.
    """
    facility_service.create(
        FacilityCreate(name="enrich-cloud", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-cloud", facility_name="enrich-cloud"),
        user=admin_user,
    )
    dataset_service.create(
        DatasetCreate(
            name="ds_cloud",
            level=1,
            url=url,
            experiment_id=experiment.id,
            facility_name="enrich-cloud",
        ),
        user=admin_user,
    )

    mock_provider = mocker.MagicMock()
    mock_provider.generate_credentials.return_value = {url: credential}
    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=mock_provider,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-cloud", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    opts = enriched[0].storage_options
    assert opts is not None
    assert opts.model_dump(exclude_none=True) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("az://container/blob", {"account_name": "acct", "anon": True}),
        (
            "abfs://container@other.dfs.core.windows.net/blob",
            {"account_name": "other", "anon": True},
        ),
        ("gs://bucket/blob", {"token": "anon"}),
    ],
)
def test_enrich_with_storage_options_public_azure_and_gcs(
    url: str,
    expected: dict,
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """Public Azure and GCS datasets get anonymous options without vending.

    An ``az://`` URL names the container but not the storage account, so the
    account comes from the Azure provider configured for the endpoint, unless
    the URL names its own.
    """
    endpoint_url = "https://acct.blob.core.windows.net"
    mocker.patch(
        "fds.services.dataset_service.config.STORAGE_PROVIDERS",
        [AzureStorageProvider(endpoint_url=endpoint_url, storage_account="acct")],
    )
    mock_provider = mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint"
    )
    facility_service.create(
        FacilityCreate(name="enrich-anon", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-anon", facility_name="enrich-anon"), user=admin_user
    )
    dataset_service.create(
        DatasetCreate(
            name="ds_public_cloud",
            level=1,
            url=url,
            endpoint_url=endpoint_url,
            experiment_id=experiment.id,
            facility_name="enrich-anon",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-anon", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    opts = enriched[0].storage_options
    assert opts is not None
    assert opts.model_dump(exclude_none=True) == expected
    mock_provider.assert_not_called()


def test_enrich_with_storage_options_unsupported_protocol(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """
    Verifies that datasets utilizing alien or unsupported storage protocols (e.g., `local://`)
    gracefully fall back without crashing the catalog retrieval pipeline.
    Their `storage_options` should safely remain `None`.
    """
    # Setup Data
    facility_service.create(
        FacilityCreate(name="enrich-dev2", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-2", facility_name="enrich-dev2"), user=admin_user
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_none",
            level=1,
            url="local://not-s3",
            experiment_id=experiment.id,
            facility_name="enrich-dev2",
        ),
        user=admin_user,
    )

    mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint",
        return_value=None,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-dev2", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    assert enriched[0].storage_options is None


def test_enrich_with_storage_options_url_absent_from_manifest(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """
    Verifies that datasets whose URL is absent from the manifest resource_map
    (e.g. provider could not obtain credentials) leave storage_options as None.
    """
    facility_service.create(
        FacilityCreate(name="enrich-dev3", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-3", facility_name="enrich-dev3"), user=admin_user
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_no_creds",
            level=1,
            url="s3://bucket/data",
            experiment_id=experiment.id,
            facility_name="enrich-dev3",
        ),
        user=admin_user,
    )

    mocker.patch(
        "fds.services.dataset_service.FileAccessService.generate_session_credentials",
        return_value=CredentialManifest(resource_map={}),
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-dev3", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    assert enriched[0].storage_options is None


def test_enrich_with_storage_options_public_dataset_no_credentials(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """
    Verifies that public datasets receive anonymous storage options without
    minting STS credentials. The credential provider must never be called.
    """
    facility_service.create(
        FacilityCreate(name="enrich-dev5", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="enrich-5", facility_name="enrich-dev5"), user=admin_user
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_public_s3",
            level=1,
            url="s3://public-bucket/data",
            experiment_id=experiment.id,
            facility_name="enrich-dev5",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )

    mock_provider = mocker.patch(
        "fds.services.file_access_service.get_provider_for_endpoint"
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "enrich-dev5", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    opts = enriched[0].storage_options
    assert isinstance(opts, FsspecS3StorageOptions)
    assert opts.anon is True
    mock_provider.assert_not_called()


def test_create_dataset_non_s3_url_has_no_storage_options_type(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    """Distributions on non-S3 URLs (HTTPS, MDSplus, etc.) opt out of automated
    storage_options — the field stays ``None`` rather than getting a misleading
    fsspec_s3 default."""
    facility_service.create(
        FacilityCreate(name="d-https", type="Test"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="s-https", facility_name="d-https"), user=admin_user
    )

    ds = dataset_service.create(
        DatasetCreate(
            name="csv_https",
            level=1,
            url="https://example.org/data.csv",
            media_type="text/csv",
            experiment_id="s-https",
            facility_name="d-https",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )
    assert ds.distributions[0].storage_options_type is None

    models = dataset_service.get_datasets_for_experiment(
        "s-https", "d-https", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)
    assert enriched[0].storage_options is None


def test_create_dataset_derives_icechunk_shape_from_media_type(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    """Omitting ``storage_options_type`` falls back to a media-type-driven
    default: icechunk media type → icechunk_s3 on the created Distribution."""
    facility_service.create(
        FacilityCreate(name="d-derive", type="Test"), user=admin_user
    )
    experiment_service.create(
        ExperimentCreate(id="s-derive", facility_name="d-derive"), user=admin_user
    )

    ds = dataset_service.create(
        DatasetCreate(
            name="ic_derived",
            level=2,
            url="s3://bucket/shots/s-derive/analysed/equilibrium",
            media_type="application/vnd.icechunk+zarr",
            experiment_id="s-derive",
            facility_name="d-derive",
        ),
        user=admin_user,
    )
    assert ds.distributions[0].storage_options_type is StorageOptionsType.ICECHUNK_S3


def test_enrich_with_storage_options_icechunk_shape(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
):
    """A distribution registered with ``storage_options_type=icechunk_s3``
    yields ``IcechunkS3StorageOptions`` (not the default fsspec shape).
    """
    facility_service.create(FacilityCreate(name="ic-dev", type="Test"), user=admin_user)
    experiment = experiment_service.create(
        ExperimentCreate(id="ic-experiment", facility_name="ic-dev"), user=admin_user
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_icechunk",
            level=2,
            url="s3://bucket/shots/ic-shot/analysed/equilibrium",
            endpoint_url="http://localhost:9000",
            storage_options_type=StorageOptionsType.ICECHUNK_S3,
            experiment_id=experiment.id,
            facility_name="ic-dev",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "ic-dev", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    opts = enriched[0].storage_options
    assert isinstance(opts, IcechunkS3StorageOptions)
    assert opts.endpoint_url == "http://localhost:9000"
    assert opts.anonymous is True
    assert opts.allow_http is True
    assert opts.force_path_style is True


def test_enrich_with_storage_options_distribution_region_override(
    facility_service: FacilityService,
    experiment_service: ExperimentService,
    dataset_service: DatasetService,
    admin_user: AuthenticatedUser,
    mocker,
):
    """When a distribution carries an explicit ``region``, the rendered
    storage_options uses that value rather than the provider config default.
    """
    from fds.core.config import S3StorageProvider

    mocker.patch(
        "fds.services.dataset_service.config.STORAGE_PROVIDERS",
        [
            S3StorageProvider(
                endpoint_url="http://localhost:9000",
                region="us-east-1",
                sts_role_arn="arn:test",
            )
        ],
    )

    facility_service.create(
        FacilityCreate(name="region-dev", type="Test"), user=admin_user
    )
    experiment = experiment_service.create(
        ExperimentCreate(id="region-experiment", facility_name="region-dev"),
        user=admin_user,
    )

    dataset_service.create(
        DatasetCreate(
            name="ds_eu",
            level=1,
            url="s3://eu-bucket/data",
            endpoint_url="http://localhost:9000",
            region="eu-west-2",
            experiment_id=experiment.id,
            facility_name="region-dev",
            access_level=AccessLevel.PUBLIC,
        ),
        user=admin_user,
    )

    models = dataset_service.get_datasets_for_experiment(
        experiment.id, "region-dev", user=admin_user
    )
    read_models = [dataset_service.to_read_model(m) for m in models]
    enriched = dataset_service.enrich_with_storage_options(read_models, admin_user)

    assert len(enriched) == 1
    opts = enriched[0].storage_options
    assert isinstance(opts, FsspecS3StorageOptions)
    assert opts.client_kwargs is not None
    assert opts.client_kwargs["region_name"] == "eu-west-2"
