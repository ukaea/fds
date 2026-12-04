from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.collection import CollectionCreate
from fds.models.coverage import Coverage, ExperimentRange
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.models.source import SourceCreate, SourceKind
from fds.services.activity_service import ActivityService
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.source_service import SourceService
from tests.conftest import statements


@pytest.fixture
def catalogue(session: Session, admin_user: AuthenticatedUser) -> int:
    """A public facility with 4 experiments of 3 datasets each, and a collection
    holding a collection for each experiment. Each experiment's datasets and collection come
    from an Activity of their own, so every row includes a different Activity. Each experiment and
    dataset has an annotation of its own, and two facility-level annotations cover
    experiment ranges. Every dataset references a calibrated geometry. Returns the
    parent collection's id."""
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak", access_level=AccessLevel.PUBLIC),
        admin_user,
    )
    collections = CollectionService(session)
    parent = collections.create(
        CollectionCreate(name="runs", access_level=AccessLevel.PUBLIC), admin_user
    )
    parent_id = parent.id
    assert parent_id is not None
    code = SourceService(session).create(
        SourceCreate(name="code", kind=SourceKind.SOFTWARE), admin_user
    )
    subjects = []
    for experiment in range(4):
        ExperimentService(session).create(
            ExperimentCreate(
                id=str(experiment),
                facility_name="MAST",
                started_at=datetime(2016, 8, 3, tzinfo=UTC)
                + timedelta(hours=experiment),
            ),
            admin_user,
        )
        DatasetService(session).create(
            DatasetCreate(
                name="elm-times",
                level=1,
                facility_name="MAST",
                experiment_id=str(experiment),
                annotates="elm",
            ),
            admin_user,
        )
        activity = ActivityService(session).create(
            ActivityCreate(
                activity_type=ActivityType.SIMULATION,
                source_id=code.id,
                source_version=f"v{experiment}",
            ),
            admin_user,
        )
        for n in range(3):
            dataset = DatasetService(session).create(
                DatasetCreate(
                    name=f"d{n}",
                    level=1,
                    facility_name="MAST",
                    experiment_id=str(experiment),
                    url=f"s3://bucket/{experiment}/{n}.zarr",
                    geometry_references=["coils"],
                    calibration_references=["gain"],
                    activity_id=activity.id,
                ),
                admin_user,
            )
            subjects.append(dataset)
        child = collections.create(
            CollectionCreate(
                name=f"run{experiment}",
                facility_name="MAST",
                experiment_id=str(experiment),
                activity_id=activity.id,
            ),
            admin_user,
        )
        assert child.id is not None
        collections.add_child_collection(parent_id, child.id, admin_user)
    for name, experiments in (("deadregion", ("0", "2")), ("coil-fault", ("1", "3"))):
        DatasetService(session).create(
            DatasetCreate(
                name=name,
                level=1,
                facility_name="MAST",
                annotates=name,
                applies_to=Coverage(
                    experiment_ranges=[
                        ExperimentRange(
                            from_experiment=experiments[0], to_experiment=experiments[1]
                        )
                    ]
                ),
            ),
            admin_user,
        )
    every_experiment = Coverage(
        experiment_ranges=[ExperimentRange(from_experiment="0", to_experiment="3")]
    )
    DatasetService(session).create(
        DatasetCreate(
            name="coil-geometry",
            level=1,
            facility_name="MAST",
            geometry_roles=["coils"],
            calibration_references=["gain"],
            applies_to=every_experiment,
        ),
        admin_user,
    )
    DatasetService(session).create(
        DatasetCreate(
            name="gain-calibration",
            level=1,
            facility_name="MAST",
            calibration_roles=["gain"],
            calibration_stage=1,
            applies_to=every_experiment,
        ),
        admin_user,
    )
    for subject in subjects:
        DatasetService(session).create(
            DatasetCreate(
                name=f"{subject.name}-mask",
                level=1,
                facility_name="MAST",
                experiment_id=subject.experiment_id,
                annotates="ufo",
                subject_dataset=subject.id,
            ),
            admin_user,
        )
    session.commit()
    # A request starts with an empty session; one left holding the seeded rows
    # would answer from memory and hide the queries.
    session.expunge_all()
    return parent_id


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/v1/datasets", {}),
        ("/v1/facilities/MAST/datasets", {}),
        ("/v1/facilities/MAST/datasets", {"include_geometry": True}),
        ("/v1/facilities/MAST/datasets", {"include_calibration": True}),
        ("/v1/facilities/MAST/datasets", {"include_annotations": True}),
        ("/v1/facilities/MAST/experiments", {}),
        ("/v1/facilities/MAST/experiments", {"include_facility": True}),
        ("/v1/facilities/MAST/experiments", {"include_annotations": True}),
        ("/v1/collections", {}),
        ("/v1/facilities/MAST/collections", {}),
        ("/v1/collections/{parent}/collections", {}),
    ],
)
def test_listing_issues_the_same_statements_whatever_the_page_size(
    test_client: TestClient,
    session: Session,
    catalogue: int,
    path: str,
    params: dict[str, Any],
):
    url = path.format(parent=catalogue)
    with statements(session) as small:
        assert len(test_client.get(url, params={**params, "limit": 2}).json()) == 2
    session.expunge_all()
    with statements(session) as large:
        assert len(test_client.get(url, params={**params, "limit": 4}).json()) == 4

    assert len(large) == len(small)


@pytest.mark.usefixtures("catalogue")
@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/v1/datasets", {}),
        ("/v1/facilities/MAST/datasets", {}),
        ("/v1/facilities/MAST/datasets", {"include_geometry": True}),
        ("/v1/facilities/MAST/datasets", {"include_calibration": True}),
        ("/v1/facilities/MAST/datasets", {"include_annotations": True}),
        ("/v1/facilities/MAST/experiments/0/datasets", {}),
        ("/v1/collections", {}),
        ("/v1/facilities/MAST/collections", {}),
    ],
)
def test_jsonld_listing_issues_the_same_statements_whatever_the_page_size(
    test_client: TestClient, session: Session, path: str, params: dict[str, Any]
):
    ld = {"Accept": "application/ld+json"}
    with statements(session) as small:
        page = test_client.get(path, params={**params, "limit": 2}, headers=ld)
        assert len(page.json()["@graph"]) == 2
    session.expunge_all()
    with statements(session) as large:
        page = test_client.get(path, params={**params, "limit": 4}, headers=ld)
        assert len(page.json()["@graph"]) == 4

    assert len(large) == len(small)


def test_reading_annotations_issues_the_same_statements_whatever_their_number(
    test_client: TestClient, session: Session, admin_user: AuthenticatedUser
):
    FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak", access_level=AccessLevel.PUBLIC),
        admin_user,
    )
    ExperimentService(session).create(
        ExperimentCreate(id="1", facility_name="MAST"), admin_user
    )
    datasets = DatasetService(session)
    subjects = []
    for count in (1, 5):
        subject = datasets.create(
            DatasetCreate(
                name=f"camera{count}", level=1, facility_name="MAST", experiment_id="1"
            ),
            admin_user,
        )
        for n in range(count):
            datasets.create(
                DatasetCreate(
                    name=f"mask{count}-{n}",
                    level=1,
                    facility_name="MAST",
                    experiment_id="1",
                    annotates="ufo",
                    subject_dataset=subject.id,
                ),
                admin_user,
            )
        subjects.append(subject.id)
    session.commit()
    session.expunge_all()

    issued = []
    for subject_id, count in zip(subjects, (1, 5), strict=True):
        with statements(session) as read:
            response = test_client.get(
                f"/v1/datasets/{subject_id}", params={"include_annotations": True}
            )
        assert len(response.json()["annotations"]) == count
        issued.append(len(read))
        session.expunge_all()

    assert issued[0] == issued[1]
