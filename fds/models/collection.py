from datetime import date
from typing import TYPE_CHECKING

from sqlmodel import (
    Column,
    Field,
    ForeignKeyConstraint,
    Relationship,
    SQLModel,
    UniqueConstraint,
)

from .mixins import (
    JSONB_COLUMN,
    DescriptiveMixin,
    IssuedMixin,
    PersistentIdentifierMixin,
    ScientificMetadataMixin,
    TimestampMixin,
)
from .policy import AccessLevel
from .scientific_metadata import ScientificProperty

if TYPE_CHECKING:
    from .activity import Activity, ActivitySummary
    from .dataset import Dataset, DatasetRead
    from .experiment import Experiment


class CollectionDataset(SQLModel, table=True):
    """Join table linking Collections to their member Datasets (``dcat:dataset``).

    A Dataset can belong to multiple Collections simultaneously. Rows are
    inserted by ``CollectionService.create`` and ``CollectionService.add_dataset``,
    and deleted by ``CollectionService.remove_dataset``.
    """

    collection: int = Field(foreign_key="collection.id", primary_key=True)
    dataset: int = Field(foreign_key="dataset.id", primary_key=True)


class CollectionMember(SQLModel, table=True):
    """Join table recording nesting of Collections (``dcat:catalog``).

    Represents the parent → child relationship when one Collection contains
    another. Rows are inserted/deleted by ``CollectionService.add_child_collection``
    and ``CollectionService.remove_child_collection``.
    """

    parent: int = Field(foreign_key="collection.id", primary_key=True)
    child: int = Field(foreign_key="collection.id", primary_key=True)


class CollectionReplacement(SQLModel, table=True):
    """One Collection replacing another: ``replacement`` is the newer
    Collection, such as a later pass of a processing chain, and ``replaced`` is
    the one it replaces. Both are filed in the same facility and experiment.

    A Collection can replace several Collections, and several can replace one.
    Deleting either Collection deletes the row.
    """

    __table_args__ = (
        ForeignKeyConstraint(["replacement"], ["collection.id"], ondelete="CASCADE"),
        ForeignKeyConstraint(["replaced"], ["collection.id"], ondelete="CASCADE"),
    )
    replacement: int = Field(primary_key=True)
    replaced: int = Field(primary_key=True, index=True)


class CollectionDatasetRead(SQLModel):
    """A Dataset membership link on a Collection (``dcat:dataset``)."""

    collection: int
    dataset: int


class CollectionMemberRead(SQLModel):
    """A child-Collection membership link (``dcat:catalog``)."""

    parent: int
    child: int


class CollectionBase(
    DescriptiveMixin,
    ScientificMetadataMixin,
    PersistentIdentifierMixin,
    IssuedMixin,
    SQLModel,
):
    """Core metadata for a Collection (maps to ``dcat:Catalog``).

    A Collection is an independently citable grouping of Datasets and/or other
    Collections, optionally produced by a named ``prov:Activity``. Collections
    exist at the same scope levels as Datasets (Global, Facility, Experiment) and share
    the same sibling URI structure — membership is expressed in metadata, not
    URI paths.

    Fields:
        name: Short, URL-safe name. Two collections can share a name only if
            they belong to different experiments or facilities. A collection is
            identified by its id, so its name can be corrected by an update.
        facility_name: Facility that scopes this collection. ``None`` for Global.
        access_level: Direct access policy. ``None`` means inherit from the
            enclosing Experiment or facility policy.
        root_url: Root access URL for all physical data in this collection.
            Format-agnostic: may be an IceChunk repository root, an FTP
            directory, an S3 prefix, or any other base location from which
            member dataset distributions are addressed. Member dataset
            ``url`` values are typically paths relative to or within this
            root. Serialised as ``dcat:accessURL`` on the collection's
            ``dcat:Distribution`` in JSON-LD. ``None`` for collections whose
            members have independent, unrelated physical locations.
        read_roles: Roles that may read this collection if it is
            restricted. ``None`` inherits from the enclosing Experiment/facility policy.
        write_roles: Roles that may change or delete this collection.
            ``None`` inherits from the enclosing Experiment/facility policy.
        allowed_idps: Trusted identity-provider issuer allowlist. ``None``
            inherits from the enclosing Experiment/facility policy.
    """

    name: str = Field(index=True)
    facility_name: str | None = Field(default=None, index=True)
    access_level: AccessLevel | None = Field(default=None, index=True)
    root_url: str | None = Field(
        default=None,
        description=(
            "Root access URL for the physical data backing this collection. "
            "Format-agnostic: may be an IceChunk repo root, an FTP directory, "
            "an S3 prefix, or similar. Member dataset urls are addressed relative "
            "to or within this root. Serialised as dcat:accessURL in JSON-LD."
        ),
    )
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this collection if it is restricted. Holding any one is "
            "enough; an empty list lets in anyone signed in. If null, the experiment's or "
            "facility's list applies."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this collection. Holding any one is enough. "
            "Only fds-admin may set it. If null, the experiment's or facility's list applies."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for this collection. If null, allowed issuers "
            "inherit from the enclosing experiment or facility policy."
        ),
        sa_column=Column(JSONB_COLUMN, nullable=True),
    )


class Collection(CollectionBase, TimestampMixin, table=True):
    """ORM table for a Collection (``dcat:Catalog``).

    A Collection is uniquely identified within the triple (facility_name, experiment_id,
    name). Experiment-scoped Collections carry FKs for both facility_name and experiment_id.
    Facility-level Collections have ``experiment_id=None``. Global Collections have both
    ``facility_name=None`` and ``experiment_id=None``.

    Dataset membership and child-Collection nesting are managed through the
    ``CollectionDataset`` and ``CollectionMember`` join tables respectively.
    The ``datasets`` relationship loads member Datasets eagerly; child
    Collections are retrieved explicitly by the service to avoid SQLModel's
    limitations with self-referential many-to-many relationships.
    """

    __table_args__ = (
        ForeignKeyConstraint(
            ["facility_name", "experiment_id"],
            ["experiment.facility_name", "experiment.id"],
        ),
        UniqueConstraint(
            "facility_name", "experiment_id", "name", name="idx_collection_context_name"
        ),
    )
    id: int | None = Field(default=None, primary_key=True)
    experiment_id: str | None = Field(default=None, index=True)
    activity_id: int | None = Field(default=None, foreign_key="activity.id", index=True)
    # The catalogue a federated record came from; NULL means it was minted in this FDS instance.
    origin: str | None = Field(default=None, index=True)

    experiment: "Experiment" = Relationship(
        back_populates="collections",
        sa_relationship_kwargs={
            "primaryjoin": (
                "and_(Collection.experiment_id==Experiment.id, "
                "Collection.facility_name==Experiment.facility_name)"
            ),
            "foreign_keys": "[Collection.experiment_id, Collection.facility_name]",
        },
    )
    activity: "Activity" = Relationship(back_populates="collections")
    # Member Datasets — managed via CollectionDataset join table.
    datasets: list["Dataset"] = Relationship(link_model=CollectionDataset)
    # Child Collections are NOT declared as a SQLModel Relationship here because
    # SQLModel cannot automatically resolve self-referential M2M join columns.
    # Use CollectionService.get_child_collections() instead.


class CollectionCreate(CollectionBase):
    """Schema for creating a Collection.

    ``experiment_id`` and ``activity_id`` are optional. A Collection can exist at
    Global, Facility, or Experiment scope, and does not require a provenance activity.
    ``datasets`` are the ids of its member Datasets, added with it.
    """

    experiment_id: str | None = None
    activity_id: int | None = None
    origin: str | None = None
    replaces: list[int] = Field(
        default_factory=list,
        description=(
            "The Collections this one replaces, such as the bundle of an earlier "
            "pass of the same processing chain, filed in the same facility and experiment."
        ),
    )
    datasets: list[int] = Field(
        default_factory=list,
        description=(
            "The ids of the Datasets the Collection holds, added with it. Adding a "
            "Dataset needs read access to it. More can be added afterwards, one at a "
            "time."
        ),
    )


class CollectionRead(CollectionBase, TimestampMixin):
    """Collection response schema.

    Member Datasets are inlined as ``DatasetRead`` objects. Child Collections
    are inlined one level deep as ``CollectionRead`` objects; their own
    ``datasets`` and ``child_collections`` fields are omitted to prevent
    unbounded recursive nesting in the response.

    ``replaces`` lists the ids of the Collections this one replaces.
    ``replaced_by`` lists those that replace it, giving only the ones the reader
    may read.
    """

    id: int
    experiment_id: str | None = None
    activity_id: int | None = None
    activity: "ActivitySummary | None" = None
    origin: str | None = None
    replaces: list[int] | None = None
    replaced_by: list[int] | None = None
    effective_access_level: AccessLevel | None = None
    datasets: list["DatasetRead"] | None = None
    child_collections: list["CollectionRead"] | None = None


class CollectionUpdate(SQLModel):
    """Schema for partial updates to a Collection.

    All fields are optional. Context fields (``facility_name``, ``experiment_id``)
    cannot be used to move a Collection between scopes — the service will
    reject any attempt to change them.
    """

    name: str | None = None
    persistent_identifier: str | None = None
    issued: date | None = None
    facility_name: str | None = None
    experiment_id: str | None = None
    activity_id: int | None = None
    access_level: AccessLevel | None = None
    title: str | None = None
    description: str | None = None
    publisher: str | None = None
    scientific_metadata: list[ScientificProperty] | None = None
    read_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may read this collection if it is restricted. Holding any one is "
            "enough; an empty list lets in anyone signed in. If null, the experiment's or "
            "facility's list applies."
        ),
    )
    write_roles: list[str] | None = Field(
        default=None,
        description=(
            "Roles that may change or delete this collection. Holding any one is enough. "
            "Only fds-admin may set it. If null, the experiment's or facility's list applies."
        ),
    )
    allowed_idps: list[str] | None = Field(
        default=None,
        description=(
            "Trusted issuer allowlist for this collection. If null, allowed issuers "
            "inherit from the enclosing experiment or facility policy."
        ),
    )
    # Replaces the whole list; an empty list or null clears it.
    replaces: list[int] | None = None
