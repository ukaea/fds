from decimal import Decimal

import pytest
from sqlmodel import Session, col, select, text

from fds.auth.security import AuthenticatedUser
from fds.models.collection import CollectionCreate
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate, ExperimentUpdate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.models.property_rows import (
    CollectionProperty,
    DatasetProperty,
    ExperimentProperty,
)
from fds.models.scientific_metadata import Extent, ScientificProperty
from fds.services.collection_service import CollectionService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService

RIG = "RIG"

NBI = ScientificProperty(
    name="nbi",
    extent=Extent(dimension="time", start=0.1, end=0.3, unit="s"),
    properties=[
        ScientificProperty(
            name="beam",
            properties=[
                ScientificProperty(name="source", value="SS"),
                ScientificProperty(name="power", value=1.6, unit="MW"),
            ],
        ),
        ScientificProperty(
            name="beam",
            properties=[
                ScientificProperty(name="source", value="SW"),
                ScientificProperty(name="power", value="1.4", unit="MW"),
            ],
        ),
    ],
)
GAS = ScientificProperty(name="gas", value="D2")


@pytest.fixture(name="experiments")
def experiments_fixture(
    session: Session, admin_user: AuthenticatedUser
) -> ExperimentService:
    FacilityService(session).create(
        FacilityCreate(name=RIG, type="Tokamak", access_level=AccessLevel.PUBLIC),
        admin_user,
    )
    return ExperimentService(session)


def add_experiment(
    experiments: ExperimentService,
    user: AuthenticatedUser,
    metadata: list[ScientificProperty],
) -> None:
    experiments.create(
        ExperimentCreate(
            id="1001",
            facility_name=RIG,
            access_level=AccessLevel.PUBLIC,
            scientific_metadata=metadata,
        ),
        user,
    )


def rows(session: Session) -> list[tuple]:
    return [
        (row.position, row.path, row.is_group, row.value, row.number, row.dimension)
        for row in session.exec(
            select(ExperimentProperty)
            .where(ExperimentProperty.experiment == "1001")
            .order_by(col(ExperimentProperty.position))
        )
    ]


def test_a_row_for_every_property_at_every_depth(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    add_experiment(
        experiments, admin_user, [ScientificProperty(name="fault", value=None), NBI]
    )
    assert rows(session) == [
        ((0,), "fault", False, None, None, None),
        ((1,), "nbi", True, None, None, "time"),
        ((1, 0), "nbi.beam", True, None, None, "time"),
        ((1, 0, 0), "nbi.beam.source", False, "SS", None, "time"),
        ((1, 0, 1), "nbi.beam.power", False, 1.6, Decimal("1.6"), "time"),
        ((1, 1), "nbi.beam", True, None, None, "time"),
        ((1, 1, 0), "nbi.beam.source", False, "SW", None, "time"),
        ((1, 1, 1), "nbi.beam.power", False, "1.4", Decimal("1.4"), "time"),
    ]


def test_a_number_too_large_to_hold_is_not_a_number(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    add_experiment(
        experiments, admin_user, [ScientificProperty(name="note", value="1e200000")]
    )
    assert rows(session) == [((0,), "note", False, "1e200000", None, None)]


def test_writing_the_metadata_replaces_the_rows(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    add_experiment(experiments, admin_user, [NBI])
    experiments.update(
        experiment_id="1001",
        facility_name=RIG,
        obj_in=ExperimentUpdate(scientific_metadata=[GAS]),
        user=admin_user,
    )
    assert rows(session) == [((0,), "gas", False, "D2", None, None)]


def test_a_write_outside_fds_replaces_the_rows(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    add_experiment(experiments, admin_user, [NBI])
    session.connection().execute(
        text(
            "UPDATE experiment SET scientific_metadata = "
            """'[{"name": "gas", "value": "D2"}]' WHERE id = '1001'"""
        )
    )
    assert rows(session) == [((0,), "gas", False, "D2", None, None)]


def test_deleting_an_experiment_deletes_its_rows(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    add_experiment(experiments, admin_user, [NBI])
    experiments.delete("1001", admin_user, RIG)
    assert rows(session) == []


def test_datasets_and_collections_have_rows_of_their_own(
    session: Session, experiments: ExperimentService, admin_user: AuthenticatedUser
):
    dataset = DatasetService(session).create(
        DatasetCreate(
            name="thermal",
            facility_name=RIG,
            access_level=AccessLevel.PUBLIC,
            scientific_metadata=[GAS],
            url="s3://data/thermal.nc",
        ),
        admin_user,
    )
    collection = CollectionService(session).create(
        CollectionCreate(name="campaign", scientific_metadata=[GAS]), admin_user
    )

    def paths(table, key):
        return session.exec(select(table.path).where(key)).all()

    assert paths(DatasetProperty, DatasetProperty.dataset == dataset.id) == ["gas"]
    assert paths(
        CollectionProperty, CollectionProperty.collection == collection.id
    ) == ["gas"]
