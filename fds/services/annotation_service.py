from collections import defaultdict
from collections.abc import Sequence

from sqlmodel import Session, col, select, tuple_

from fds.models.dataset import Dataset, DatasetReplacement
from fds.models.experiment import Experiment
from fds.models.identity import AuthenticatedUser
from fds.services.coverage import CoverageMatcher
from fds.services.replacements import not_replaced


class AnnotationService:
    """Find the annotations to include when a dataset or an experiment is read.

    An annotation is a Dataset with ``annotates`` set, marking where something
    happens, such as ELM times. It is attached to one of three things:

    - a dataset, named in ``subject_dataset``, such as a mask over one camera
      signal;
    - an experiment, such as the ELM times for that experiment;
    - a facility, with ``applies_to`` naming the experiments it covers.

    A dataset read includes the annotations attached to that dataset. An experiment
    read includes those attached to the experiment and the facility annotations that
    cover it, but not those attached to the experiment's datasets.

    An annotation is left out when the reader may read one that replaces it, so
    a correction is not shown beside the annotation it corrects.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    def for_datasets(
        self, datasets: Sequence[Dataset], *, user: AuthenticatedUser
    ) -> list[list[Dataset]]:
        """The annotations attached to each of ``datasets``, in the same order."""
        ids = {dataset.id for dataset in datasets} - {None}
        by_subject: defaultdict[int | None, list[Dataset]] = defaultdict(list)
        if ids:
            statement = select(Dataset).where(
                col(Dataset.subject_dataset).in_(ids),
                not_replaced(self.session, Dataset, DatasetReplacement, user),
            )
            for annotation in self.session.exec(statement):
                by_subject[annotation.subject_dataset].append(annotation)
        return [by_subject[dataset.id] for dataset in datasets]

    def for_experiments(
        self, experiments: Sequence[Experiment], *, user: AuthenticatedUser
    ) -> list[list[Dataset]]:
        """For each of ``experiments``, in the same order, the annotations attached to
        it and the facility annotations whose ``applies_to`` covers it. All the
        experiments are looked up together.
        """
        if not experiments:
            return []
        experiment_frame = self.session.exec(
            select(Dataset).where(
                tuple_(Dataset.facility_name, Dataset.experiment_id).in_(
                    {
                        (experiment.facility_name, experiment.id)
                        for experiment in experiments
                    }
                ),
                col(Dataset.annotates).is_not(None),
                col(Dataset.subject_dataset).is_(None),
                not_replaced(self.session, Dataset, DatasetReplacement, user),
            )
        ).all()
        by_experiment: defaultdict[tuple[str | None, str | None], list[Dataset]] = (
            defaultdict(list)
        )
        for annotation in experiment_frame:
            by_experiment[annotation.facility_name, annotation.experiment_id].append(
                annotation
            )

        facility_level = self.session.exec(
            select(Dataset).where(
                col(Dataset.facility_name).in_(
                    {experiment.facility_name for experiment in experiments}
                ),
                col(Dataset.experiment_id).is_(None),
                col(Dataset.annotates).is_not(None),
                not_replaced(self.session, Dataset, DatasetReplacement, user),
            )
        ).all()
        coverage = CoverageMatcher(self.session)
        coverage.load(facility_level)
        return [
            by_experiment[experiment.facility_name, experiment.id]
            + [
                version
                for version in facility_level
                if version.facility_name == experiment.facility_name
                and coverage.covers_version(version, experiment)
            ]
            for experiment in experiments
        ]
