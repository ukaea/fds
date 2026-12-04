from typing import TYPE_CHECKING, Self

from pydantic import model_validator
from sqlmodel import Column, Field, Relationship, SQLModel

from .mixins import (
    JSONB_COLUMN,
    DescriptiveMixin,
    PersistentIdentifierMixin,
    TimestampMixin,
)
from .policy import AccessLevel

EXPERIMENT_LABEL_PATTERN = r"^[a-z]+([ -][a-z]+)*$"
EXPERIMENT_LABEL_DESCRIPTION = (
    "The singular noun this facility's users use for an experiment, in lower case, "
    "such as 'shot' or 'pulse'. Pages showing this facility's experiments use it in "
    "place of 'experiment', adding 's' for the plural."
)

if TYPE_CHECKING:
    from .experiment import Experiment
    from .source import Source


class FacilityBase(DescriptiveMixin, PersistentIdentifierMixin, SQLModel):
    name: str = Field(index=True, unique=True)
    type: str | None = Field(default=None, index=True)
    began_operations: str | None = None
    status: str | None = Field(default=None, index=True)
    experiment_label: str = Field(
        default="experiment",
        schema_extra={"pattern": EXPERIMENT_LABEL_PATTERN},
        description=EXPERIMENT_LABEL_DESCRIPTION,
    )
    access_level: AccessLevel | None = Field(default=None, index=True)
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this facility's restricted records and get credentials "
            "for their embargoed and restricted data. Holding any one is enough; an "
            "empty list lets in anyone signed in. Records under the facility that set no "
            "list of their own use this one."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this facility and create, change and delete "
            "the records under it. Holding any one is enough. Only fds-admin may set it. "
            "Records under the facility that set no list of their own use this one."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for resources under this facility. If null, any "
            "globally trusted issuer is permitted unless a narrower context defines "
            "its own issuer policy."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )


class Facility(FacilityBase, TimestampMixin, table=True):
    id: int | None = Field(default=None, primary_key=True, index=True)
    experiments: list["Experiment"] = Relationship(
        back_populates="facility",
        sa_relationship_kwargs={
            "primaryjoin": "Facility.name==Experiment.facility_name",
            "foreign_keys": "[Experiment.facility_name]",
        },
    )
    sources: list["Source"] = Relationship(back_populates="facility")


class FacilityCreate(FacilityBase):
    pass


class FacilityRead(FacilityBase, TimestampMixin):
    id: int
    effective_access_level: AccessLevel | None = None


class FacilityUpdate(SQLModel):
    name: str | None = None
    persistent_identifier: str | None = None
    type: str | None = None
    began_operations: str | None = None
    status: str | None = None
    experiment_label: str | None = Field(
        default=None,
        schema_extra={"pattern": EXPERIMENT_LABEL_PATTERN},
        description=EXPERIMENT_LABEL_DESCRIPTION,
    )
    access_level: AccessLevel | None = None
    title: str | None = None
    description: str | None = None
    publisher: str | None = None
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this facility's restricted records and get credentials "
            "for their embargoed and restricted data. Holding any one is enough; an "
            "empty list lets in anyone signed in. Records under the facility that set no "
            "list of their own use this one."
        ),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this facility and create, change and delete "
            "the records under it. Holding any one is enough. Only fds-admin may set it. "
            "Records under the facility that set no list of their own use this one."
        ),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for resources under this facility. If null, any "
            "globally trusted issuer is permitted unless a narrower context defines "
            "its own issuer policy."
        ),
    )

    @model_validator(mode="after")
    def keeps_an_experiment_label(self) -> Self:
        if (
            "experiment_label" in self.model_fields_set
            and self.experiment_label is None
        ):
            raise ValueError("experiment_label cannot be null")
        return self
