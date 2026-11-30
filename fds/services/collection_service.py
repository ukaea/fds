from collections.abc import Iterator, Sequence
from typing import Any

import structlog
from psycopg.errors import UniqueViolation
from sqlalchemy import ColumnElement
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from sqlmodel import Session, col, select

from fds.auth.access_control import (
    check_read,
    get_effective_access_level,
    get_effective_policy,
    get_effective_policies,
    validate_policy_fields,
)
from fds.core.config import config
from fds.auth.permissions import check_device_admin, check_is_admin
from fds.core.context import ReadTier
from fds.core.naming import normalise_device_name
from fds.models.activity import Activity, ActivityType
from fds.models.available_properties import AvailableProperties
from fds.models.collection import (
    Collection,
    CollectionCreate,
    CollectionDataset,
    CollectionMember,
    CollectionRead,
    CollectionReplacement,
    CollectionUpdate,
)
from fds.models.dataset import Dataset, DatasetRead
from fds.models.device import Device
from fds.models.shot import Shot
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.models.scope import CatalogueScope, DeviceScope
from fds.services import replacements
from fds.services.activity_service import ActivityService
from fds.services.available_properties import (
    DEFAULT_MAX_VALUES,
    available_properties,
)
from fds.services.base_service import BaseService
from fds.services.dataset_service import (
    DatasetService,
    activity_node_loads,
    readable_activity_inputs,
)
from fds.services.exceptions import (
    ConflictError,
    DeviceNotFoundError,
    FDSValidationError,
    ForbiddenError,
    ResourceNotFoundError,
)
from fds.services.filters import (
    activity_clauses,
    property_clauses,
    property_conditions,
    scope_clauses,
    shot_id_prefix_clauses,
)
from fds.services.jsonld import (
    collection_node,
    generate_context,
    map_collection_to_dcat,
)
from fds.services.shot_service import ShotService
from fds.services.visibility import (
    read_page,
    read_pages_by_group,
    readable_clause,
    readable_only,
)

logger = structlog.get_logger(__name__)

# How many members a collection read inlines; the member endpoints page the rest.
INLINE_MEMBERS = 100


class CollectionService(BaseService[Collection, CollectionCreate, CollectionUpdate]):
    """Service for managing Collections (``dcat:Catalog``).

    Handles CRUD operations, dataset membership, child-collection nesting, and
    access control for Collections at all three scope levels (Global, Device,
    Shot). Access control mirrors ``DatasetService``: each Collection inherits
    its effective policy from the enclosing Shot → Device hierarchy when no
    explicit ``access_level`` is set.
    """

    def __init__(self, session: Session):
        """Initialise the service with a database session."""
        super().__init__(model=Collection, session=session)

    def check_read_access(
        self,
        collection: Collection,
        user: AuthenticatedUser,
        tier: ReadTier = ReadTier.READ,
    ) -> None:
        """Enforce read access, and record it when the resource is not public."""
        check_read(collection, self.session, user, tier)

    def create(self, obj_in: CollectionCreate, user: AuthenticatedUser) -> Collection:
        """Create a new Collection at Global, Device, or Shot scope.

        Validates policy invariants, verifies the referenced Shot/Device
        exists, checks for name collisions within the scope, and enforces
        tiered write authorization (device admin for Device/Shot scope,
        global admin for Global scope).
        """
        # 0. Validate policy invariants before any DB work
        validate_policy_fields(
            obj_in.access_level,
            obj_in.required_scopes,
            obj_in.allowed_idps,
        )
        obj_in.device_name = normalise_device_name(obj_in.device_name)

        # 1. Determine and validate context
        if obj_in.shot_id:
            if not obj_in.device_name:
                raise FDSValidationError(
                    "device_name is required when specifying a shot_id"
                )
            shot_service = ShotService(self.session)
            shot = shot_service.get((obj_in.device_name, obj_in.shot_id))
            if not shot:
                raise ResourceNotFoundError(
                    f"Shot {obj_in.shot_id} not found for device {obj_in.device_name}"
                )
            check_device_admin(user, obj_in.device_name)

        elif obj_in.device_name:
            self._require_device(obj_in.device_name)
            check_device_admin(user, obj_in.device_name)

        else:
            check_is_admin(user)

        # 2. Check for name collisions within scope
        existing = self.get_by_name_in_context(
            name=obj_in.name,
            device_name=obj_in.device_name,
            shot_id=obj_in.shot_id,
            user=user,
        )
        if existing:
            raise ConflictError(
                f"Collection '{obj_in.name}' already exists in this context"
            )

        replacements.check_replaces(
            self.session,
            Collection,
            CollectionReplacement,
            obj_in.replaces,
            device_name=obj_in.device_name,
            shot_id=obj_in.shot_id,
        )

        # 3. Persist
        origin = obj_in.origin
        db_obj = Collection.model_validate(obj_in, update={"origin": origin})
        self.session.add(db_obj)
        try:
            self.session.commit()
        except IntegrityError as e:
            self.session.rollback()
            raise ConflictError(
                f"Collection '{obj_in.name}' already exists in this context"
            ) from e
        if obj_in.replaces:
            assert db_obj.id is not None
            replacements.write_replaces(
                self.session, CollectionReplacement, db_obj.id, set(obj_in.replaces)
            )
            self.session.commit()
        self.session.refresh(db_obj)
        return db_obj

    def update(
        self, *, id: int, obj_in: CollectionUpdate, user: AuthenticatedUser
    ) -> Collection:
        """Partially update a Collection by internal ID.

        Enforces write authorization based on the Collection's existing scope.
        Rejects attempts to move the Collection between device or shot contexts.
        Re-validates policy fields using the merged (existing + incoming) state
        to catch invariant violations introduced by partial updates.
        """
        db_obj = self.get(id)
        if not db_obj:
            raise ResourceNotFoundError(f"Collection {id} not found")

        if db_obj.device_name:
            check_device_admin(user, db_obj.device_name)
        else:
            check_is_admin(user)

        if obj_in.device_name is not None:
            obj_in.device_name = normalise_device_name(obj_in.device_name)

        # Prevent context moves
        sent = obj_in.model_fields_set
        if "device_name" in sent and obj_in.device_name != db_obj.device_name:
            raise ForbiddenError("Cannot move a Collection between device contexts")
        if "shot_id" in sent and obj_in.shot_id != db_obj.shot_id:
            raise ForbiddenError("Cannot move a Collection between shots")

        # Validate the merged policy state
        update_data = obj_in.model_dump(exclude_unset=True)
        if "name" in update_data and update_data["name"] is None:
            raise FDSValidationError("Collection name cannot be null")
        effective_access_level = update_data.get("access_level", db_obj.access_level)
        effective_required_scopes = update_data.get(
            "required_scopes", db_obj.required_scopes
        )
        effective_allowed_idps = update_data.get("allowed_idps", db_obj.allowed_idps)
        validate_policy_fields(
            effective_access_level,
            effective_required_scopes,
            effective_allowed_idps,
        )

        name = update_data.get("name", db_obj.name)
        duplicate = select(Collection).where(
            Collection.id != id,
            Collection.name == name,
            Collection.device_name
            == update_data.get("device_name", db_obj.device_name),
            Collection.shot_id == update_data.get("shot_id", db_obj.shot_id),
        )
        if self.session.exec(duplicate).first() is not None:
            raise ConflictError(f"Collection '{name}' already exists in this context")

        # ``replaces`` is kept in the collectionreplacement table, not on the
        # collection row, so the update below skips it and the links are
        # written here.
        if "replaces" in update_data:
            assert db_obj.id is not None
            wanted = set(update_data["replaces"] or [])
            replacements.check_replaces(
                self.session,
                Collection,
                CollectionReplacement,
                wanted,
                device_name=db_obj.device_name,
                shot_id=db_obj.shot_id,
                record_id=db_obj.id,
            )
            replacements.write_replaces(
                self.session, CollectionReplacement, db_obj.id, wanted
            )

        try:
            return self.update_unchecked(db_obj=db_obj, obj_in=obj_in)
        except IntegrityError as e:
            self.session.rollback()
            if not isinstance(e.orig, UniqueViolation):
                raise
            raise ConflictError(
                f"Collection '{name}' already exists in this context"
            ) from e

    def delete(self, id: int, user: AuthenticatedUser) -> bool:
        """Delete a Collection by internal ID.

        Enforces write authorization. Deleting a Collection removes it from all
        parent Collections via cascade on the ``CollectionMember`` join rows.
        Member Datasets are not affected — membership records are removed but
        the Datasets themselves remain unchanged.
        """
        db_obj = self.get(id)
        if not db_obj:
            raise ResourceNotFoundError(f"Collection {id} not found")

        if db_obj.device_name:
            check_device_admin(user, db_obj.device_name)
        else:
            check_is_admin(user)

        return self.delete_unchecked(id)

    def _require_device(self, device_name: str) -> None:
        name = normalise_device_name(device_name)
        if not self.session.exec(select(Device).where(Device.name == name)).first():
            raise DeviceNotFoundError(f"Device '{device_name}' not found")

    def _listing_clauses(
        self,
        *,
        device_name: str | None = None,
        shot_id: str | None = None,
        scope: CatalogueScope | DeviceScope = CatalogueScope.ALL,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        shot_id_prefix: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
        user: AuthenticatedUser,
    ) -> list[ColumnElement[bool]]:
        """The clauses for the collections a listing asks for, before access.

        The listings and the property summaries both use them, so a summary's
        ``total`` counts the collections the matching listing returns. A
        collection is left out when ``user`` may read a collection that replaces
        it, unless ``include_replaced``.
        """
        clauses = scope_clauses(
            col(Collection.device_name), col(Collection.shot_id), scope
        )
        if device_name is not None:
            clauses.append(
                col(Collection.device_name) == normalise_device_name(device_name)
            )
        if shot_id is not None:
            clauses.append(col(Collection.shot_id) == shot_id)
        if name is not None:
            clauses.append(col(Collection.name) == name)
        return [
            *clauses,
            *shot_id_prefix_clauses(col(Collection.shot_id), shot_id_prefix),
            *property_clauses(Collection, properties),
            *activity_clauses(
                col(Collection.activity_id), activity_type, source, activity_id
            ),
            *(
                []
                if include_replaced
                else [
                    replacements.not_replaced(
                        self.session, Collection, CollectionReplacement, user
                    )
                ]
            ),
        ]

    def _page(
        self,
        clauses: list[ColumnElement[bool]],
        user: AuthenticatedUser,
        offset: int,
        limit: int,
    ) -> Sequence[Collection]:
        statement = select(Collection).where(*clauses).order_by(col(Collection.id))
        return read_page(
            self.session, Collection, statement, user, offset=offset, limit=limit
        )

    def get_multi(
        self,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        scope: CatalogueScope = CatalogueScope.ALL,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        shot_id_prefix: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Collection]:
        """Return every Collection, filtered by access level.

        ``scope`` picks one kind: ``GLOBAL`` for the collections attached to no
        device, ``DEVICE`` for those attached to a device but not to a shot,
        ``SHOT`` for those attached to a shot.
        """
        clauses = self._listing_clauses(
            scope=scope,
            name=name,
            properties=properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            shot_id_prefix=shot_id_prefix,
            include_replaced=include_replaced,
            user=user,
        )
        return self._page(clauses, user, offset, limit)

    def stream(
        self,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        device_name: str | None = None,
        shot_id: str | None = None,
        batch_size: int | None = None,
    ) -> Iterator[Collection]:
        """Yield Collections the user can read, fetched in batches via ``yield_per``.

        Mirrors the list endpoint filter semantics: passing ``device_name``
        and/or ``shot_id`` narrows the scope. With no filters, every
        Collection the user can read is yielded.

        Per-row access filtering uses :meth:`is_accessible`, which never raises.
        Rows the user cannot read are silently skipped.

        The ``Collection → Shot → Device`` chain is eager-loaded so the
        per-row access-level inheritance walk does not trigger N+1 queries
        inside the stream. Member datasets and child collections are *not*
        eager-loaded — the streaming export emits flat metadata only;
        clients pull membership separately by Collection ID.
        """
        if batch_size is None:
            batch_size = config.EXPORT_BATCH_SIZE

        statement = select(Collection).options(
            selectinload(Collection.shot).selectinload(Shot.device),  # type: ignore[arg-type]
        )
        if device_name is not None:
            statement = statement.where(Collection.device_name == device_name)
        if shot_id is not None:
            statement = statement.where(Collection.shot_id == shot_id)
        statement = statement.execution_options(yield_per=batch_size)

        for collection in self.session.exec(statement):
            try: 
                self.check_read_access(collection, user)
            except ForbiddenError:
                continue
            else:
                yield collection

    def available_properties(
        self,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        device_name: str | None = None,
        scope: CatalogueScope | DeviceScope = CatalogueScope.ALL,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        shot_id_prefix: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
        max_values: int = DEFAULT_MAX_VALUES,
        include_constant: bool = False,
    ) -> AvailableProperties:
        """The properties the matching collections carry, for building a filter.

        Takes the same filters as the listing, so ``total`` counts the matching
        collections this caller may read. With ``device_name`` it summarises that
        device's listing, without it the root listing.
        """
        if device_name is not None:
            self._require_device(device_name)
        where = self._listing_clauses(
            device_name=device_name,
            scope=scope,
            name=name,
            properties=properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            shot_id_prefix=shot_id_prefix,
            include_replaced=include_replaced,
            user=user,
        )
        where.append(
            readable_clause(
                self.session, Collection, user, select(Collection).where(*where)
            )
        )
        return available_properties(
            self.session,
            Collection,
            where=where,
            conditions=property_conditions(properties),
            max_values=max_values,
            include_constant=include_constant,
        )

    def get_by_name_in_context(
        self,
        name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        device_name: str | None = None,
        shot_id: str | None = None,
    ) -> Collection | None:
        """Retrieve a Collection by name within its scope, enforcing read access.

        Returns ``None`` if no matching Collection exists or if the user does
        not have read access.
        """
        statement = select(Collection).where(
            Collection.name == name,
            Collection.device_name == normalise_device_name(device_name),
            Collection.shot_id == shot_id,
        )
        collection = self.session.exec(statement).first()
        if collection:
            self.check_read_access(collection, user)
        return collection

    def get_collections_for_device(
        self,
        device_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        scope: DeviceScope = DeviceScope.ALL,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        shot_id_prefix: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Collection]:
        """Return a device's Collections, filtered by access level.

        These are the collections attached to the device as a whole and those
        attached to its shots. ``scope`` picks one of the two: ``DEVICE`` or
        ``SHOT``.
        """
        clauses = self._listing_clauses(
            device_name=device_name,
            scope=scope,
            name=name,
            properties=properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            shot_id_prefix=shot_id_prefix,
            include_replaced=include_replaced,
            user=user,
        )
        return self._page(clauses, user, offset, limit)

    def get_collections_for_shot(
        self,
        shot_id: str,
        device_name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
        offset: int = 0,
        limit: int = 100,
        name: str | None = None,
        properties: list[str] | None = None,
        activity_type: ActivityType | None = None,
        source: str | None = None,
        activity_id: int | None = None,
        include_replaced: bool = False,
    ) -> Sequence[Collection]:
        """Return all Collections scoped to a specific shot, filtered by access."""
        clauses = self._listing_clauses(
            device_name=device_name,
            shot_id=shot_id,
            name=name,
            properties=properties,
            activity_type=activity_type,
            source=source,
            activity_id=activity_id,
            include_replaced=include_replaced,
            user=user,
        )
        return self._page(clauses, user, offset, limit)

    def add_dataset(
        self, collection_id: int, dataset_id: int, user: AuthenticatedUser
    ) -> CollectionDataset:
        """Add a Dataset to a Collection as a member (``dcat:dataset``).

        Enforces write authorization on the Collection's scope. Raises
        ``ResourceNotFoundError`` if either the Collection or Dataset does not
        exist, and ``ConflictError`` if the Dataset is already a member.
        """
        collection = self.get(collection_id)
        if not collection:
            raise ResourceNotFoundError(f"Collection {collection_id} not found")

        dataset = self.session.get(Dataset, dataset_id)
        if not dataset:
            raise ResourceNotFoundError(f"Dataset {dataset_id} not found")

        self._check_write_auth(collection, user)

        existing = self.session.get(CollectionDataset, (collection_id, dataset_id))
        if existing:
            raise ConflictError(
                f"Dataset {dataset_id} is already a member of Collection {collection_id}"
            )

        membership = CollectionDataset(collection=collection_id, dataset=dataset_id)
        self.session.add(membership)
        self.session.commit()
        return membership

    def remove_dataset(
        self, collection_id: int, dataset_id: int, user: AuthenticatedUser
    ) -> None:
        """Remove a Dataset from a Collection.

        Enforces write authorization. Raises ``ResourceNotFoundError`` if the
        Collection does not exist or the Dataset is not currently a member.
        """
        collection = self.get(collection_id)
        if not collection:
            raise ResourceNotFoundError(f"Collection {collection_id} not found")

        self._check_write_auth(collection, user)

        membership = self.session.get(CollectionDataset, (collection_id, dataset_id))
        if not membership:
            raise ResourceNotFoundError(
                f"Dataset {dataset_id} is not a member of Collection {collection_id}"
            )

        self.session.delete(membership)
        self.session.commit()

    def add_child_collection(
        self, parent_id: int, child_id: int, user: AuthenticatedUser
    ) -> CollectionMember:
        """Nest a child Collection inside a parent Collection (``dcat:catalog``).

        Enforces write authorization on the parent Collection's scope. Raises
        ``ResourceNotFoundError`` if either Collection does not exist,
        ``ConflictError`` if the child is already nested, and
        ``FDSValidationError`` if adding the child would create a cycle.
        """
        if parent_id == child_id:
            raise FDSValidationError("A Collection cannot contain itself")

        parent = self.get(parent_id)
        if not parent:
            raise ResourceNotFoundError(f"Collection {parent_id} not found")

        child = self.get(child_id)
        if not child:
            raise ResourceNotFoundError(f"Collection {child_id} not found")

        self._check_write_auth(parent, user)

        existing = self.session.get(CollectionMember, (parent_id, child_id))
        if existing:
            raise ConflictError(
                f"Collection {child_id} is already a child of Collection {parent_id}"
            )

        if self._contains_collection(child_id, parent_id):
            raise FDSValidationError("Nesting these Collections would create a cycle")

        membership = CollectionMember(parent=parent_id, child=child_id)
        self.session.add(membership)
        self.session.commit()
        return membership

    def _contains_collection(self, collection_id: int, descendant_id: int) -> bool:
        """Whether a collection contains another at any depth.

        Walk membership links directly: read filtering or paging must not hide
        a path back to the proposed parent. The visited set keeps the walk finite
        over cycles already stored before validation was introduced.
        """
        seen: set[int] = set()
        frontier = [collection_id]
        while frontier:
            current = frontier.pop()
            if current == descendant_id:
                return True
            if current in seen:
                continue
            seen.add(current)
            children = self.session.exec(
                select(CollectionMember.child).where(CollectionMember.parent == current)
            ).all()
            frontier.extend(children)
        return False

    def remove_child_collection(
        self, parent_id: int, child_id: int, user: AuthenticatedUser
    ) -> None:
        """Remove a child Collection from a parent Collection.

        Enforces write authorization on the parent. Raises
        ``ResourceNotFoundError`` if the parent does not exist or the child is
        not currently nested within it.
        """
        parent = self.get(parent_id)
        if not parent:
            raise ResourceNotFoundError(f"Collection {parent_id} not found")

        self._check_write_auth(parent, user)

        membership = self.session.get(CollectionMember, (parent_id, child_id))
        if not membership:
            raise ResourceNotFoundError(
                f"Collection {child_id} is not a child of Collection {parent_id}"
            )

        self.session.delete(membership)
        self.session.commit()

    def to_read_model(
        self,
        collection: Collection,
        include_storage_options: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> CollectionRead:
        """Convert a Collection ORM object to a ``CollectionRead`` DTO.

        The first ``INLINE_MEMBERS`` member Datasets are inlined as
        ``DatasetRead`` objects, and the first ``INLINE_MEMBERS`` child
        Collections one level deep, without their own members. Pass
        ``include_storage_options=True`` to include short-lived credentials on
        each dataset.
        """
        (read,) = self.to_read_models([collection], include_storage_options, user)
        return read

    def _inline_members(
        self, collections: Sequence[Collection], user: AuthenticatedUser
    ) -> tuple[dict[Any, list[Dataset]], dict[Any, list[Collection]]]:
        """The first members ``user`` may read of each collection, keyed by its id:
        its datasets, then its child collections. Read for all of them at once."""
        ids = [c.id for c in collections if c.id is not None]
        members = read_pages_by_group(
            self.session,
            Dataset,
            select(Dataset)
            .join(CollectionDataset, col(CollectionDataset.dataset) == Dataset.id)
            .where(col(CollectionDataset.collection).in_(ids)),
            col(CollectionDataset.collection),
            user,
            limit=INLINE_MEMBERS,
        )
        children = read_pages_by_group(
            self.session,
            Collection,
            select(Collection)
            .join(CollectionMember, col(CollectionMember.child) == Collection.id)
            .where(col(CollectionMember.parent).in_(ids)),
            col(CollectionMember.parent),
            user,
            limit=INLINE_MEMBERS,
        )
        return members, children

    def to_dcat_listing(
        self,
        collections: Sequence[Collection],
        base_url: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> dict[str, Any]:
        """A page of a collection listing as one JSON-LD document.

        Its ``@graph`` holds each collection's ``dcat:Catalog`` node, in order,
        without FDS's record of it. Members, Activities and replacements are
        loaded for all the collections at once.
        """
        ids = [c.id for c in collections if c.id is not None]
        if ids:
            self.session.exec(
                select(Collection)
                .where(col(Collection.id).in_(ids))
                .options(*activity_node_loads(Collection.activity))
            ).all()
        members, children = self._inline_members(collections, user)
        links = replacements.replaces_and_replaced_by(
            self.session, Collection, CollectionReplacement, collections, user
        )
        inputs = readable_activity_inputs(self.session, collections, user)
        return {
            "@context": generate_context(),
            "@graph": [
                collection_node(
                    collection,
                    base_url,
                    datasets=members.get(collection.id, []),
                    child_collections=children.get(collection.id, []),
                    activity_inputs=activity_inputs,
                    replaces=links.get(collection.id, ([], []))[0],
                    replaced_by=links.get(collection.id, ([], []))[1],
                )
                for collection, activity_inputs in zip(collections, inputs, strict=True)
            ],
        }

    def to_read_models(
        self,
        collections: Sequence[Collection],
        include_storage_options: bool = False,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> list[CollectionRead]:
        """Batch convert Collection ORM objects to ``CollectionRead`` DTOs.

        Members are read for the whole batch at once, so a listing issues the
        same statements however many collections it returns.
        """
        members, children = self._inline_members(collections, user)

        # A dataset or child in several of these collections is read once.
        unique_members = {d.id: d for page in members.values() for d in page}
        member_reads: dict[int | None, DatasetRead] = {
            read.id: read
            for read in DatasetService(self.session).to_read_models(
                list(unique_members.values()),
                include_storage_options=include_storage_options,
                user=user,
            )
        }
        unique_children = {c.id: c for page in children.values() for c in page}
        child_reads: dict[int | None, CollectionRead] = {
            read.id: read
            for read in self.to_summary_read_models(
                list(unique_children.values()), user
            )
        }
        policies = get_effective_policies(collections, self.session)
        activities = ActivityService(self.session).get_summaries(
            c.activity_id for c in collections
        )
        links = replacements.replaces_and_replaced_by(
            self.session, Collection, CollectionReplacement, collections, user
        )

        return [
            CollectionRead.model_validate(
                collection,
                update={
                    "effective_access_level": policy.access_level,
                    "replaces": links.get(collection.id, ([], []))[0] or None,
                    "replaced_by": links.get(collection.id, ([], []))[1] or None,
                    "activity": (
                        activities.get(collection.activity_id)
                        if collection.activity_id
                        else None
                    ),
                    "datasets": [
                        member_reads[d.id] for d in members.get(collection.id, [])
                    ]
                    or None,
                    "child_collections": [
                        child_reads[c.id] for c in children.get(collection.id, [])
                    ]
                    or None,
                },
            )
            for collection, policy in zip(collections, policies, strict=True)
        ]
    
    def to_flat_read_model(self, collection: Collection) -> CollectionRead:
        """Convert a Collection to a ``CollectionRead`` without inlined members.

        Used by the streaming export so the per-row payload stays bounded:
        ``datasets`` and ``child_collections`` are set to ``None``; clients
        fetch membership separately by Collection ID. ``effective_access_level``
        is still resolved via the inheritance chain.
        """
        activities = ActivityService(self.session).get_summaries([collection.activity_id])

        return CollectionRead.model_validate(
            collection,
            update={
                "effective_access_level": get_effective_access_level(
                    collection, self.session
                ),
                "activity": (
                    activities.get(collection.activity_id)
                    if collection.activity_id
                    else None
                ),
                "datasets": None,
                "child_collections": None,
            },
        )

    def _check_write_auth(
        self, collection: Collection, user: AuthenticatedUser
    ) -> None:
        """Assert the user has write access to the given Collection's scope.

        Device-scoped Collections (and Shot-scoped ones, which inherit device
        context) require Device Admin. Global Collections require global Admin.
        """
        if collection.device_name:
            check_device_admin(user, collection.device_name)
        else:
            check_is_admin(user)

    def to_summary_read_models(
        self,
        collections: Sequence[Collection],
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> list[CollectionRead]:
        """``CollectionRead`` DTOs without their members, as listed inside a parent."""
        policies = get_effective_policies(collections, self.session)
        activities = ActivityService(self.session).get_summaries(
            c.activity_id for c in collections
        )
        links = replacements.replaces_and_replaced_by(
            self.session, Collection, CollectionReplacement, collections, user
        )
        return [
            CollectionRead.model_validate(
                c,
                update={
                    "effective_access_level": policy.access_level,
                    "replaces": links.get(c.id, ([], []))[0] or None,
                    "replaced_by": links.get(c.id, ([], []))[1] or None,
                    "activity": activities.get(c.activity_id)
                    if c.activity_id
                    else None,
                    "datasets": None,
                    "child_collections": None,
                },
            )
            for c, policy in zip(collections, policies, strict=True)
        ]

    def get_member_datasets(
        self,
        collection_id: int | None,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Dataset]:
        """Return a page of the Datasets that are members of a Collection, by id.

        Returns an empty list if ``collection_id`` is ``None`` (unpersisted Collection).
        """
        if collection_id is None:
            return []
        statement = (
            select(Dataset)
            .join(CollectionDataset, col(CollectionDataset.dataset) == Dataset.id)
            .where(col(CollectionDataset.collection) == collection_id)
            .order_by(col(Dataset.id))
        )
        return read_page(
            self.session, Dataset, statement, user, offset=offset, limit=limit
        )

    def get_child_collections(
        self,
        parent_id: int | None,
        user: AuthenticatedUser = ANONYMOUS_USER,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Collection]:
        """Return a page of the Collections nested directly inside a parent, by id.

        Returns an empty list if ``parent_id`` is ``None`` (unpersisted Collection).
        """
        if parent_id is None:
            return []
        statement = (
            select(Collection)
            .join(CollectionMember, col(CollectionMember.child) == Collection.id)
            .where(col(CollectionMember.parent) == parent_id)
            .order_by(col(Collection.id))
        )
        return read_page(
            self.session, Collection, statement, user, offset=offset, limit=limit
        )

    def get_readable_or_raise(
        self, collection_id: int, user: AuthenticatedUser
    ) -> Collection:
        """Retrieve a Collection by id, enforcing read access."""
        collection = self.get(collection_id)
        if not collection:
            raise ResourceNotFoundError(f"Collection {collection_id} not found")
        self.check_read_access(collection, user)
        return collection

    def get_activity(self, collection_id: int, user: AuthenticatedUser) -> Activity:
        """The Activity the collection bundles, for a caller who may read it.

        The collection's read check runs before the "no associated activity" 404,
        so the response does not reveal whether a collection the caller cannot
        read has an Activity recorded.
        """
        collection = self.get_readable_or_raise(collection_id, user)
        if not collection.activity_id:
            raise ResourceNotFoundError(
                f"Collection {collection_id} has no associated activity"
            )
        activity = self.session.get(Activity, collection.activity_id)
        if not activity:
            raise ResourceNotFoundError(f"Activity {collection.activity_id} not found")
        return activity

    def to_dcat(
        self, collection: Collection, base_url: str, user: AuthenticatedUser
    ) -> dict:
        """The collection's ``dcat:Catalog`` document, with the same members as its read."""
        replaces, replaced_by = replacements.replaces_and_replaced_by(
            self.session, Collection, CollectionReplacement, [collection], user
        ).get(collection.id, ([], []))
        return map_collection_to_dcat(
            collection,
            base_url,
            replaces=replaces,
            replaced_by=replaced_by,
            datasets=self.get_member_datasets(
                collection.id, user, limit=INLINE_MEMBERS
            ),
            child_collections=self.get_child_collections(
                collection.id, user, limit=INLINE_MEMBERS
            ),
            activity_inputs=(
                readable_only(self.session, collection.activity.input_datasets, user)
                if collection.activity
                else []
            ),
        )
