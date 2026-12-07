import pytest
from sqlalchemy import JSON, Column
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Session, SQLModel, col, select

import fds.models  # noqa: F401  (registers every table)
from fds.auth.security import AuthenticatedUser
from fds.models.facility import Facility, FacilityCreate
from fds.services.facility_service import FacilityService

JSON_COLUMNS = [
    column
    for table in SQLModel.metadata.tables.values()
    for column in table.columns
    if isinstance(column.type, JSON)
]


@pytest.mark.parametrize("column", JSON_COLUMNS, ids=str)
def test_every_json_column_is_jsonb_storing_none_as_sql_null(column: Column):
    assert isinstance(column.type, JSONB)
    assert column.type.none_as_null


def test_an_unset_value_is_stored_as_sql_null(
    session: Session, admin_user: AuthenticatedUser
):
    facility = FacilityService(session).create(
        FacilityCreate(name="MAST", type="Tokamak"), admin_user
    )

    unset = session.exec(
        select(col(Facility.read_roles).is_(None)).where(Facility.name == facility.name)
    ).one()

    assert unset
