from typing import cast

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from fds.auth.access_control import (
    check_policy_update,
    check_read,
    check_write,
    get_effective_access_level,
    validate_allowed_idps,
)
from fds.auth.permissions import check_is_admin
from fds.core.naming import normalise_facility_name
from fds.models.experiment import Experiment
from fds.models.facility import Facility, FacilityCreate, FacilityRead, FacilityUpdate
from fds.models.identity import ANONYMOUS_USER, AuthenticatedUser
from fds.models.source import Source
from fds.services.base_service import BaseService
from fds.services.exceptions import ConflictError, FacilityNotFoundError, ForbiddenError
from fds.services.visibility import read_page


class FacilityService(BaseService[Facility, FacilityCreate, FacilityUpdate]):
    """
    Service for facility CRUD operations.

    Facilities are identified externally by *name* (e.g. "MAST", "JET").
    Names are case-insensitive: they are stored lower-cased and every lookup
    normalises its input, so ``title`` carries the canonical display form.
    The surrogate ``id`` column is a persistence detail for ORM relations;
    it is not a valid retrieval key at the service boundary.
    Use ``get_by_name`` for all external lookups.
    """

    def __init__(self, session: Session):
        super().__init__(model=Facility, session=session)

    def get(self, id: object) -> Facility:
        raise NotImplementedError(
            "FacilityService does not support lookup by id. "
            "Use get_by_name(name, user) instead."
        )

    def get_multi(
        self,
        *,
        user: AuthenticatedUser = ANONYMOUS_USER,
        offset: int = 0,
        limit: int = 100,
    ) -> list[Facility]:
        """Get facilities with metadata visibility filtering applied."""
        statement = select(Facility).order_by(col(Facility.id))
        return read_page(
            self.session, Facility, statement, user, offset=offset, limit=limit
        )

    def get_by_name(
        self,
        name: str,
        user: AuthenticatedUser = ANONYMOUS_USER,
    ) -> Facility:
        """Resolve a facility by name, enforcing read access.

        Raises ``FacilityNotFoundError`` if the facility does not exist.
        Raises ``ForbiddenError`` if ``user`` lacks read access.
        """
        facility = self._get_by_name(name)
        check_read(facility, self.session, user)
        return facility

    def _get_by_name(self, name: str) -> Facility:
        """Internal lookup by name with no access check.

        Used by admin mutation paths (update/delete) where read policy
        should not gate the operation.  Raises ``FacilityNotFoundError``
        if the facility does not exist.
        """
        result = self.session.exec(
            select(Facility).where(Facility.name == normalise_facility_name(name))
        )
        facility = result.first()
        if not facility:
            raise FacilityNotFoundError(f"Facility '{name}' not found")
        return facility

    def create(self, obj_in: FacilityCreate, user: AuthenticatedUser) -> Facility:
        """
        Create a new facility. Requires fds-admin.
        """
        validate_allowed_idps(obj_in.allowed_idps)
        check_is_admin(user)
        obj_in.name = cast(str, normalise_facility_name(obj_in.name))
        try:
            return self.create_unchecked(obj_in)
        except IntegrityError as e:
            self.session.rollback()
            raise ConflictError(f"Facility '{obj_in.name}' already exists") from e

    def update(
        self,
        *,
        facility_name: str,
        obj_in: FacilityUpdate,
        user: AuthenticatedUser,
    ) -> Facility:
        """
        Update a facility by name. Requires one of its write roles, and
        fds-admin to change those. Resolves the facility internally.
        """
        db_obj = self._get_by_name(facility_name)
        check_write(db_obj, self.session, user)
        if obj_in.name is not None:
            obj_in.name = normalise_facility_name(obj_in.name)
        update_data = obj_in.model_dump(exclude_unset=True)
        if "name" in update_data and update_data["name"] != db_obj.name:
            raise ForbiddenError("Cannot rename a facility")
        check_policy_update(user, db_obj, update_data)
        return self.update_unchecked(db_obj=db_obj, obj_in=obj_in)

    def delete(self, facility_name: str, user: AuthenticatedUser) -> bool:
        """
        Delete a facility by name. Requires one of its write roles.
        """
        facility = self._get_by_name(facility_name)
        check_write(facility, self.session, user)
        self._reject_if_occupied(facility)
        self.session.delete(facility)
        self.session.commit()
        return True

    def _reject_if_occupied(self, facility: Facility) -> None:
        experiments = self.session.exec(
            select(func.count())
            .select_from(Experiment)
            .where(Experiment.facility_name == facility.name)
        ).one()
        sources = self.session.exec(
            select(func.count())
            .select_from(Source)
            .where(Source.facility_id == facility.id)
        ).one()

        held = [
            f"{count} {noun if count == 1 else noun + 's'}"
            for count, noun in ((experiments, "experiment"), (sources, "source"))
            if count
        ]
        if held:
            raise ConflictError(
                f"Facility '{facility.name}' holds {' and '.join(held)}, "
                "which would be deleted with it."
            )

    def to_read_model(self, facility: Facility) -> FacilityRead:
        """
        Converts a Facility ORM object to a FacilityRead DTO, including the effective access level.
        """
        read_model = FacilityRead.model_validate(facility)
        read_model.effective_access_level = get_effective_access_level(
            facility, self.session
        )
        return read_model
