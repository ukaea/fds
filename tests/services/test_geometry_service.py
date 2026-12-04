"""Reference-geometry resolution and validation."""

from datetime import UTC, datetime

import pytest
from sqlmodel import Session

from fds.models.coverage import Coverage, DateRange, ExperimentRange
from fds.models.dataset import DatasetCreate, DatasetUpdate
from fds.models.experiment import ExperimentCreate
from fds.models.facility import FacilityCreate
from fds.services.exceptions import ConflictError, FDSValidationError
from fds.services.experiment_service import ExperimentService
from fds.services.facility_service import FacilityService
from tests.conftest import statements

pytestmark = pytest.mark.usefixtures("facility")


def test_resolve_explicit_experiment(geometry, make_version, get_experiment):
    version = make_version("v", ["pos"], Coverage(experiments=["100"]))
    assert geometry.resolve(get_experiment("100"), ["pos"])["pos"].id == version.id
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"] is None


def test_resolve_experiment_range(geometry, make_version, get_experiment):
    coverage = Coverage(
        experiment_ranges=[ExperimentRange(from_experiment="100", to_experiment="200")]
    )
    version = make_version("v", ["pos"], coverage)
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"].id == version.id
    # The endpoint experiment is inclusive.
    assert geometry.resolve(get_experiment("200"), ["pos"])["pos"].id == version.id
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"] is None


def test_resolve_date_range(geometry, make_version, get_experiment):
    coverage = Coverage(
        date_ranges=[
            DateRange(from_date=datetime(2008, 1, 1), to_date=datetime(2009, 1, 1))
        ]
    )
    version = make_version("v", ["pos"], coverage)
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"].id == version.id
    # Half-open: an experiment at the exact end date is not covered.
    assert geometry.resolve(get_experiment("200"), ["pos"])["pos"] is None
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"] is None


def test_resolve_open_ended_experiment_range(geometry, make_version, get_experiment):
    coverage = Coverage(experiment_ranges=[ExperimentRange(from_experiment="200")])
    version = make_version("v", ["pos"], coverage)
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"].id == version.id
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"] is None


def test_resolve_open_ended_date_range(geometry, make_version, get_experiment):
    coverage = Coverage(date_ranges=[DateRange(from_date=datetime(2009, 1, 1))])
    version = make_version("v", ["pos"], coverage)
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"].id == version.id
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"] is None


def test_resolve_uncovered_experiment(geometry, make_version, get_experiment):
    make_version("v", ["pos"], Coverage(experiments=["100"]))
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"] is None


def test_resolve_undated_experiment_explicit_only(
    geometry, make_version, get_experiment
):
    explicit = make_version("explicit", ["pos"], Coverage(experiments=["undated"]))
    make_version(
        "ranged",
        ["other"],
        Coverage(date_ranges=[DateRange(from_date=datetime(2000, 1, 1))]),
    )
    undated = get_experiment("undated")
    assert geometry.resolve(undated, ["pos"])["pos"].id == explicit.id
    # A range never covers an undated experiment.
    assert geometry.resolve(undated, ["other"])["other"] is None


def test_resolve_multiple_references(geometry, make_version, get_experiment):
    thomson = make_version("thomson", ["thomson"], Coverage(experiments=["150"]))
    bolo = make_version("bolo", ["bolometer"], Coverage(experiments=["150"]))
    resolved = geometry.resolve(get_experiment("150"), ["thomson", "bolometer"])
    assert resolved["thomson"].id == thomson.id
    assert resolved["bolometer"].id == bolo.id


def test_resolve_multi_role_bundle(geometry, make_version, get_experiment):
    bundle = make_version(
        "bundle", ["thomson", "bolometer"], Coverage(experiments=["150"])
    )
    resolved = geometry.resolve(get_experiment("150"), ["thomson", "bolometer"])
    assert resolved["thomson"].id == bundle.id
    assert resolved["bolometer"].id == bundle.id


def test_resolve_carve_out_blip(geometry, make_version, get_experiment):
    surrounding = make_version(
        "surrounding",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="150"),
                ExperimentRange(from_experiment="201", to_experiment="300"),
            ]
        ),
    )
    blip = make_version("blip", ["pos"], Coverage(experiments=["200"]))
    assert geometry.resolve(get_experiment("200"), ["pos"])["pos"].id == blip.id
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"].id == surrounding.id
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"].id == surrounding.id


def test_global_geometry_roles_rejected(make_global_version):
    coverage = Coverage(date_ranges=[DateRange(from_date=datetime(2008, 1, 1))])
    with pytest.raises(FDSValidationError):
        make_global_version("a", ["pos"], coverage)


def test_global_geometry_references_rejected(datasets, admin_user):
    with pytest.raises(FDSValidationError):
        datasets.create(
            DatasetCreate(
                name="global_signal",
                level=2,
                geometry_references=["pos"],
                url="s3://signals/global.zarr",
            ),
            user=admin_user,
        )


def test_experiment_level_geometry_version_rejected(make_version):
    with pytest.raises(FDSValidationError):
        make_version(
            "experiment_level_geom",
            ["pos"],
            Coverage(experiments=["150"]),
            experiment_id="150",
        )


def test_experiment_level_signal_may_reference_geometry(
    geometry, make_version, make_signal, get_experiment
):
    version = make_version("geom", ["pos"], Coverage(experiments=["150"]))
    assert make_signal(["pos"]).id is not None
    assert geometry.resolve(get_experiment("150"), ["pos"])["pos"].id == version.id


def test_cross_facility_same_role_window_allowed(
    session: Session, datasets, make_version, admin_user
):
    window = Coverage(experiments=["150"])
    make_version("mast_ver", ["pos"], window)
    # Same role and experiment id on a second facility is a separate scope, so no conflict.
    FacilityService(session).create(
        FacilityCreate(name="NSTX", type="Tokamak"), admin_user
    )
    ExperimentService(session).create(
        ExperimentCreate(
            id="150", facility_name="NSTX", started_at=datetime(2008, 6, 1)
        ),
        admin_user,
    )
    datasets.create(
        DatasetCreate(
            name="nstx_ver",
            level=0,
            facility_name="NSTX",
            geometry_roles=["pos"],
            applies_to=window,
            url="s3://geometry/nstx.nc",
        ),
        user=admin_user,
    )


def test_overlap_explicit_ids_rejected(make_version):
    make_version("a", ["pos"], Coverage(experiments=["100"]))
    with pytest.raises(FDSValidationError):
        make_version("b", ["pos"], Coverage(experiments=["100"]))


def test_duplicate_version_is_conflict_not_overlap(make_version):
    """Re-registering the identical version reads as a duplicate (409), not the
    coverage-overlap validation error (422) a *differently named* version covering
    the same experiment raises — the version would otherwise trivially overlap itself."""
    make_version("v", ["pos"], Coverage(experiments=["100"]))
    with pytest.raises(ConflictError):
        make_version("v", ["pos"], Coverage(experiments=["100"]))


def test_overlap_intervals_rejected(make_version):
    make_version(
        "a",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="200")
            ]
        ),
    )
    with pytest.raises(FDSValidationError):
        make_version(
            "b",
            ["pos"],
            Coverage(
                experiment_ranges=[
                    ExperimentRange(from_experiment="150", to_experiment="300")
                ]
            ),
        )


def test_overlap_explicit_inside_interval_rejected(make_version):
    make_version(
        "a",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="300")
            ]
        ),
    )
    with pytest.raises(FDSValidationError):
        make_version("b", ["pos"], Coverage(experiments=["200"]))


def test_adjacent_windows_allowed(make_version):
    make_version(
        "a",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="200")
            ]
        ),
    )
    # Starts at experiment 201, the day after experiment 200 — touching but not overlapping.
    make_version(
        "b",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="201", to_experiment="300")
            ]
        ),
    )


def test_touching_date_windows_allowed(make_version):
    make_version(
        "a",
        ["pos"],
        Coverage(
            date_ranges=[
                DateRange(from_date=datetime(2008, 1, 1), to_date=datetime(2009, 1, 1))
            ]
        ),
    )
    make_version(
        "b",
        ["pos"],
        Coverage(
            date_ranges=[
                DateRange(from_date=datetime(2009, 1, 1), to_date=datetime(2010, 1, 1))
            ]
        ),
    )


def test_same_experiment_different_role_allowed(make_version):
    make_version("a", ["thomson"], Coverage(experiments=["100"]))
    make_version("b", ["bolometer"], Coverage(experiments=["100"]))


def test_missing_range_endpoint_rejected(make_version):
    coverage = Coverage(experiment_ranges=[ExperimentRange(from_experiment="999")])
    with pytest.raises(FDSValidationError):
        make_version("a", ["pos"], coverage)


def test_endpoint_without_started_at_rejected(make_version):
    coverage = Coverage(experiment_ranges=[ExperimentRange(from_experiment="undated")])
    with pytest.raises(FDSValidationError):
        make_version("a", ["pos"], coverage)


def test_started_at_edit_into_window_rejected(make_version, update_experiment):
    make_version(
        "ranged",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="150")
            ]
        ),
    )
    make_version("explicit", ["pos"], Coverage(experiments=["300"]))
    # Moving experiment 300 into the ranged window would make it covered by both.
    with pytest.raises(FDSValidationError):
        update_experiment("300", started_at=datetime(2008, 3, 1))


def test_harmless_started_at_edit_allowed(make_version, update_experiment):
    make_version(
        "ranged",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="150")
            ]
        ),
    )
    make_version("explicit", ["pos"], Coverage(experiments=["300"]))
    updated = update_experiment("300", started_at=datetime(2011, 1, 1))
    assert updated.started_at == datetime(2011, 1, 1, tzinfo=UTC)


def test_validation_issues_the_same_statements_whatever_the_number_of_versions(
    make_version, update_experiment, session
):
    make_version("explicit", ["pos"], Coverage(experiments=["100", "150"]))
    creating, editing = [], []
    for name, start, end, year in (
        ("v1", "200", "201", 2011),
        ("v2", "300", "300", 2012),
    ):
        coverage = Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment=start, to_experiment=end)
            ]
        )
        session.expunge_all()
        with statements(session) as issued:
            make_version(name, ["pos"], coverage)
        creating.append(len(issued))
        session.expunge_all()
        with statements(session) as issued:
            update_experiment("undated", started_at=datetime(year, 1, 1))
        editing.append(len(issued))

    assert creating[0] == creating[1]
    assert editing[0] == editing[1]


def test_delete_explicit_member_rejected(make_version, delete_experiment):
    make_version("explicit", ["pos"], Coverage(experiments=["300"]))
    with pytest.raises(FDSValidationError):
        delete_experiment("300")


def test_delete_range_endpoint_rejected(make_version, delete_experiment):
    make_version(
        "ranged",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="150")
            ]
        ),
    )
    with pytest.raises(FDSValidationError):
        delete_experiment("100")


def test_delete_unreferenced_experiment_allowed(make_version, delete_experiment):
    make_version("explicit", ["pos"], Coverage(experiments=["300"]))
    assert delete_experiment("150") is True


def test_update_version_excludes_self_from_overlap(
    datasets, geometry, make_version, get_experiment, admin_user
):
    version = make_version(
        "v",
        ["pos"],
        Coverage(
            experiment_ranges=[
                ExperimentRange(from_experiment="100", to_experiment="150")
            ]
        ),
    )
    # Widening the same version must not conflict with itself.
    datasets.update(
        id=version.id,
        obj_in=DatasetUpdate(
            applies_to=Coverage(
                experiment_ranges=[
                    ExperimentRange(from_experiment="100", to_experiment="300")
                ]
            )
        ),
        user=admin_user,
    )
    assert geometry.resolve(get_experiment("300"), ["pos"])["pos"].id == version.id
