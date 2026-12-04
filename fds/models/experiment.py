from datetime import date
from typing import TYPE_CHECKING

from sqlmodel import Column, Field, PrimaryKeyConstraint, Relationship, SQLModel

from fds.core.timeutils import UTCDatetime

from .mixins import (
    JSONB_COLUMN,
    IssuedMixin,
    PersistentIdentifierMixin,
    ScientificMetadataMixin,
    TimestampMixin,
)
from .policy import AccessLevel
from .scientific_metadata import ScientificProperty

if TYPE_CHECKING:
    from .collection import Collection
    from .dataset import Dataset, DatasetRead
    from .facility import Facility, FacilityRead


class ExperimentBase(
    ScientificMetadataMixin, PersistentIdentifierMixin, IssuedMixin, SQLModel
):
    id: str = Field(index=True)
    started_at: UTCDatetime | None = Field(default=None, index=True)
    ended_at: UTCDatetime | None = Field(default=None, index=True)
    duration: float | None = Field(
        default=None,
        description=(
            "Experiment duration in seconds. Optional. If started_at and ended_at are both "
            "set, duration must equal the interval between them."
        ),
    )
    t0_at: UTCDatetime | None = Field(
        default=None,
        description=(
            "Wall-clock instant of the experiment's relative time base zero (t=0), e.g. "
            "plasma breakdown; may differ from started_at. "
        ),
    )
    description: str | None = Field(default=None)
    publisher: str | None = Field(default=None, index=True)
    creator: str | None = Field(default=None, index=True)
    access_level: AccessLevel | None = Field(default=None, index=True)
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this experiment's restricted records and get credentials for "
            "their embargoed and restricted data. Holding any one is enough; an empty "
            "list lets in anyone signed in. If null, the facility's list applies."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this experiment and create, change and delete the "
            "records in it. Holding any one is enough. Only fds-admin may set it. If "
            "null, the facility's list applies."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for this experiment. If null, allowed issuers "
            "inherit from the enclosing facility policy."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )


class Experiment(ExperimentBase, TimestampMixin, table=True):
    __table_args__ = (PrimaryKeyConstraint("facility_name", "id"),)
    id: str = Field(primary_key=True)
    facility_name: str = Field(
        foreign_key="facility.name", primary_key=True, index=True
    )

    facility: "Facility" = Relationship(
        back_populates="experiments",
        sa_relationship_kwargs={
            "primaryjoin": "Experiment.facility_name==Facility.name",
            "foreign_keys": "[Experiment.facility_name]",
        },
    )
    datasets: list["Dataset"] = Relationship(
        back_populates="experiment",
        sa_relationship_kwargs={
            "primaryjoin": "and_(Experiment.id==Dataset.experiment_id, Experiment.facility_name==Dataset.facility_name)",
            "foreign_keys": "[Dataset.experiment_id, Dataset.facility_name]",
        },
    )
    collections: list["Collection"] = Relationship(
        back_populates="experiment",
        sa_relationship_kwargs={
            "primaryjoin": (
                "and_(Experiment.id==Collection.experiment_id, "
                "Experiment.facility_name==Collection.facility_name)"
            ),
            "foreign_keys": "[Collection.experiment_id, Collection.facility_name]",
        },
    )


class ExperimentCreate(ExperimentBase):
    facility_name: str | None = None


class ExperimentRead(ExperimentBase, TimestampMixin):
    effective_access_level: AccessLevel | None = None
    facility_name: str | None = None
    facility: "FacilityRead | None" = None
    annotations: list["DatasetRead"] | None = None


class ExperimentUpdate(SQLModel):
    persistent_identifier: str | None = None
    issued: date | None = None
    started_at: UTCDatetime | None = None
    ended_at: UTCDatetime | None = None
    duration: float | None = None
    t0_at: UTCDatetime | None = None
    description: str | None = None
    publisher: str | None = None
    creator: str | None = None
    access_level: AccessLevel | None = None
    facility_name: str | None = None
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this experiment's restricted records and get credentials for "
            "their embargoed and restricted data. Holding any one is enough; an empty "
            "list lets in anyone signed in. If null, the facility's list applies."
        ),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this experiment and create, change and delete the "
            "records in it. Holding any one is enough. Only fds-admin may set it. If "
            "null, the facility's list applies."
        ),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for this experiment. If null, allowed issuers "
            "inherit from the enclosing facility policy."
        ),
    )
    scientific_metadata: list[ScientificProperty] | None = None
