FACILITY = "/facilities/{name}"
EXPERIMENT = "/facilities/{name}/experiments/{experiment_id}"
DATASET = "/datasets/{id}"
COLLECTION = "/collections/{id}"
SOURCE = "/sources/{id}"
ACTIVITY = "/activities/{id}"
CATALOG = "/catalog"


class Identifiers:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def facility(self, name: str) -> str:
        return self.base + FACILITY.format(name=name)

    def experiment(self, facility_name: str, experiment_id: object) -> str:
        return self.base + EXPERIMENT.format(
            name=facility_name, experiment_id=experiment_id
        )

    def dataset(self, id: object) -> str:
        return self.base + DATASET.format(id=id)

    def collection(self, id: object) -> str:
        return self.base + COLLECTION.format(id=id)

    def source(self, id: object) -> str:
        return self.base + SOURCE.format(id=id)

    def activity(self, id: object) -> str:
        return self.base + ACTIVITY.format(id=id)

    def catalog(self) -> str:
        return self.base + CATALOG


def resolve_base(configured: str, request_origin: str) -> str:
    return configured.strip().rstrip("/") or request_origin.rstrip("/")
