from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session

from fds.auth.security import AuthenticatedUser
from fds.models.activity import ActivityCreate, ActivityType
from fds.models.coverage import Coverage, ExperimentRange
from fds.models.dataset import DatasetCreate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.models.policy import AccessLevel
from fds.services.activity_service import ActivityService
from fds.services.annotation_service import AnnotationService
from fds.services.dataset_service import DatasetService
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from fds.services.jsonld import map_dataset_to_dcat, map_experiment_to_dcat
from tests.conftest import resource

_STARTED_AT = datetime(2016, 8, 3, 14, 32, tzinfo=UTC)


@pytest.fixture(name="experiment_service")
def _experiment_service(session: Session) -> ExperimentService:
    return ExperimentService(session)


@pytest.fixture(name="dataset_service")
def _dataset_service(session: Session) -> DatasetService:
    return DatasetService(session)


def _make_public_dataset(
    dataset_service: DatasetService,
    admin: AuthenticatedUser,
    name: str,
    level: int = 2,
    **fields,
):
    return dataset_service.create(
        DatasetCreate(
            name=name,
            level=level,
            facility_name="DEV",
            access_level=AccessLevel.PUBLIC,
            **fields,
        ),
        user=admin,
    )


def _make_team_dataset(
    dataset_service: DatasetService, admin: AuthenticatedUser, name: str, **fields
):
    return dataset_service.create(
        DatasetCreate(
            name=name,
            facility_name="DEV",
            access_level=AccessLevel.RESTRICTED,
            read_roles=["dev_team"],
            **fields,
        ),
        user=admin,
    )


def _scene(session: Session, admin_user: AuthenticatedUser) -> dict:
    """A facility, an experiment, a signal dataset, and one annotation attached to each
    of the dataset, the experiment and the facility."""
    dataset_service = DatasetService(session)
    experiment_service = ExperimentService(session)
    FacilityService(session).create(FacilityCreate(name="DEV"), user=admin_user)
    experiment_service.create(
        ExperimentCreate(id="100", facility_name="DEV", started_at=_STARTED_AT),
        user=admin_user,
    )
    experiment_service.create(
        ExperimentCreate(id="500", facility_name="DEV"), user=admin_user
    )

    signal = _make_public_dataset(
        dataset_service, admin_user, "camera", experiment_id="100", level=1
    )
    return {
        "signal": signal,
        # dataset frame: subject is a specific dataset (lives in the experiment too)
        "dataset_frame": _make_public_dataset(
            dataset_service,
            admin_user,
            "ufo-mask",
            experiment_id="100",
            annotates="ufo",
            subject_dataset=signal.id,
        ),
        # experiment frame: belongs to the experiment, no dataset subject
        "experiment_frame": _make_public_dataset(
            dataset_service,
            admin_user,
            "elm-times",
            experiment_id="100",
            annotates="elm",
        ),
        # facility frame: facility-level, coverage includes experiment 100
        "facility_frame": _make_public_dataset(
            dataset_service,
            admin_user,
            "deadregion",
            annotates="deadregion",
            applies_to=Coverage(experiments=["100"]),
        ),
    }


def test_dataset_frame_resolves_on_its_dataset(session, admin_user):
    scene = _scene(session, admin_user)
    [annotations] = AnnotationService(session).for_datasets(
        [scene["signal"]], user=admin_user
    )
    assert [a.name for a in annotations] == ["ufo-mask"]


def test_experiment_frame_and_facility_frame_resolve_on_the_experiment(
    experiment_service, session, admin_user
):
    _scene(session, admin_user)
    experiment = experiment_service.get(("DEV", "100"))
    [annotations] = AnnotationService(session).for_experiments(
        [experiment], user=admin_user
    )
    names = {a.name for a in annotations}
    assert names == {"elm-times", "deadregion"}
    # No cross-surfacing: the dataset-frame annotation does not leak into experiment frame.
    assert "ufo-mask" not in names


def test_facility_frame_coverage_excludes_uncovered_experiment(
    experiment_service, session, admin_user
):
    _scene(session, admin_user)
    experiment = experiment_service.get(("DEV", "500"))
    # 500 is not covered by the dead-region and has no experiment-frame annotation.
    assert AnnotationService(session).for_experiments(
        [experiment], user=admin_user
    ) == [[]]


def test_a_replaced_annotation_is_left_out(
    dataset_service, experiment_service, session, admin_user
):
    scene = _scene(session, admin_user)
    correction = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS), user=admin_user
    )
    _make_public_dataset(
        dataset_service,
        admin_user,
        "elm-times",
        experiment_id="100",
        annotates="elm",
        activity_id=correction.id,
        replaces=[scene["experiment_frame"].id],
    )

    [annotations] = AnnotationService(session).for_experiments(
        [experiment_service.get(("DEV", "100"))], user=admin_user
    )

    elm = [a for a in annotations if a.name == "elm-times"]
    assert [a.activity_id for a in elm] == [correction.id]


def test_an_annotation_stays_for_a_reader_who_cannot_read_its_replacement(
    dataset_service, experiment_service, session, admin_user
):
    scene = _scene(session, admin_user)
    correction = ActivityService(session).create(
        ActivityCreate(activity_type=ActivityType.ANALYSIS), user=admin_user
    )
    dataset_service.create(
        DatasetCreate(
            name="elm-times",
            level=2,
            facility_name="DEV",
            experiment_id="100",
            annotates="elm",
            access_level=AccessLevel.RESTRICTED,
            activity_id=correction.id,
            replaces=[scene["experiment_frame"].id],
        ),
        user=admin_user,
    )
    experiment = experiment_service.get(("DEV", "100"))

    as_public = experiment_service.to_read_model(experiment, include_annotations=True)
    as_admin = experiment_service.to_read_model(
        experiment, include_annotations=True, user=admin_user
    )

    assert [a.id for a in as_public.annotations or [] if a.name == "elm-times"] == [
        scene["experiment_frame"].id
    ]
    assert [
        a.activity_id for a in as_admin.annotations or [] if a.name == "elm-times"
    ] == [correction.id]


def test_include_annotations_on_dataset_read(dataset_service, session, admin_user):
    scene = _scene(session, admin_user)
    read = dataset_service.to_read_model(scene["signal"], include_annotations=True)
    assert read.annotations is not None
    assert [a.name for a in read.annotations] == ["ufo-mask"]


def test_include_annotations_on_experiment_read(
    experiment_service, session, admin_user
):
    _scene(session, admin_user)
    read = experiment_service.to_read_model(
        experiment_service.get(("DEV", "100")), include_annotations=True
    )
    assert read.annotations is not None
    assert {a.name for a in read.annotations} == {"elm-times", "deadregion"}


def test_facility_frame_annotation_resolves_on_every_experiment_it_covers(
    dataset_service, experiment_service, admin_user, session
):
    _scene(session, admin_user)
    experiment_service.create(
        ExperimentCreate(
            id="101", facility_name="DEV", started_at=_STARTED_AT + timedelta(hours=1)
        ),
        user=admin_user,
    )
    _make_public_dataset(
        dataset_service,
        admin_user,
        "coil-fault",
        annotates="fault",
        applies_to=Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="101")
            ]
        ),
    )
    experiments = [
        experiment_service.get(("DEV", experiment_id))
        for experiment_id in ("100", "101", "500")
    ]

    reads = experiment_service.to_read_models(experiments, include_annotations=True)

    assert [{a.name for a in read.annotations or []} for read in reads] == [
        {"elm-times", "deadregion", "coil-fault"},
        {"coil-fault"},
        set(),
    ]


def test_no_annotations_resolved_by_default(
    dataset_service, experiment_service, session, admin_user
):
    scene = _scene(session, admin_user)
    assert dataset_service.to_read_model(scene["signal"]).annotations is None
    assert (
        experiment_service.to_read_model(
            experiment_service.get(("DEV", "100"))
        ).annotations
        is None
    )


def test_dataset_jsonld_emits_annotation_qualified_relation(
    dataset_service, session, admin_user
):
    scene = _scene(session, admin_user)
    read = dataset_service.to_read_model(scene["signal"], include_annotations=True)
    doc = resource(
        map_dataset_to_dcat(read, "http://testserver", annotations=read.annotations)
    )
    relations = doc["dcat:qualifiedRelation"]
    assert len(relations) == 1
    assert relations[0]["@type"] == "dcat:Relationship"
    assert relations[0]["dcat:hadRole"]["@id"] == "fuel:annotation"


def test_experiment_jsonld_emits_annotation_qualified_relations(
    experiment_service, session, admin_user
):
    _scene(session, admin_user)
    read = experiment_service.to_read_model(
        experiment_service.get(("DEV", "100")), include_annotations=True
    )
    doc = resource(
        map_experiment_to_dcat(read, "http://testserver", annotations=read.annotations)
    )
    relations = doc["dcat:qualifiedRelation"]
    # experiment-frame (elm-times) + facility-frame (deadregion)
    assert len(relations) == 2
    assert all(r["dcat:hadRole"]["@id"] == "fuel:annotation" for r in relations)


def test_annotations_resolved_only_where_readable(
    dataset_service, experiment_service, admin_user, session
):
    scene = _scene(session, admin_user)
    _make_team_dataset(
        dataset_service,
        admin_user,
        "ufo-review",
        experiment_id="100",
        annotates="ufo",
        subject_dataset=scene["signal"].id,
    )
    _make_team_dataset(
        dataset_service, admin_user, "elm-review", experiment_id="100", annotates="elm"
    )
    experiment = experiment_service.get(("DEV", "100"))

    dataset_read = dataset_service.to_read_model(
        scene["signal"], include_annotations=True
    )
    experiment_read = experiment_service.to_read_model(
        experiment, include_annotations=True
    )
    experiment_doc = resource(
        experiment_service.to_dcat(
            experiment, "http://testserver", include_annotations=True
        )
    )

    assert [a.name for a in dataset_read.annotations or []] == ["ufo-mask"]
    assert {a.name for a in experiment_read.annotations or []} == {
        "elm-times",
        "deadregion",
    }
    assert len(experiment_doc["dcat:qualifiedRelation"]) == 2
    team_read = experiment_service.to_read_model(
        experiment,
        include_annotations=True,
        user=AuthenticatedUser(id="member", roles=("dev_team",)),
    )
    assert "elm-review" in {a.name for a in team_read.annotations or []}
