"""rename device to facility and shot to experiment

Revision ID: 0f87a1425224
Revises: 6b241c5d6229
Create Date: 2026-12-04 17:38:43.696182

Written by hand: Alembic cannot tell a rename from a dropped table and a new
one. Tables, columns, indexes, constraints and the sequence are renamed in
place, so no row is copied. The trigger that fills the experiment property
table names its table and columns in its body, so it is replaced. Coverage
stored on datasets has its keys renamed. Existing facilities get the
experiment label 'shot', the word FDS used until now.

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = '0f87a1425224'
down_revision: Union[str, Sequence[str], None] = '6b241c5d6229'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TABLES = [
    ('device', 'facility'),
    ('shot', 'experiment'),
    ('shotproperty', 'experimentproperty'),
]

# (table, old column, new column), naming each table by its new name.
COLUMNS = [
    ('experiment', 'device_name', 'facility_name'),
    ('experiment', 'shot_at', 'started_at'),
    ('experiment', 'shot_end', 'ended_at'),
    ('experiment', 'shot_duration', 'duration'),
    ('experimentproperty', 'device_name', 'facility_name'),
    ('experimentproperty', 'shot', 'experiment'),
    ('dataset', 'device_name', 'facility_name'),
    ('dataset', 'shot_id', 'experiment_id'),
    ('collection', 'device_name', 'facility_name'),
    ('collection', 'shot_id', 'experiment_id'),
    ('source', 'device_id', 'facility_id'),
]

INDEXES = [
    ('ix_device_access_level', 'ix_facility_access_level'),
    ('ix_device_created_at', 'ix_facility_created_at'),
    ('ix_device_creator', 'ix_facility_creator'),
    ('ix_device_id', 'ix_facility_id'),
    ('ix_device_name', 'ix_facility_name'),
    ('ix_device_publisher', 'ix_facility_publisher'),
    ('ix_device_status', 'ix_facility_status'),
    ('ix_device_title', 'ix_facility_title'),
    ('ix_device_type', 'ix_facility_type'),
    ('ix_device_updated_at', 'ix_facility_updated_at'),
    ('ix_shot_access_level', 'ix_experiment_access_level'),
    ('ix_shot_created_at', 'ix_experiment_created_at'),
    ('ix_shot_creator', 'ix_experiment_creator'),
    ('ix_shot_device_name', 'ix_experiment_facility_name'),
    ('ix_shot_publisher', 'ix_experiment_publisher'),
    ('ix_shot_shot_at', 'ix_experiment_started_at'),
    ('ix_shot_shot_end', 'ix_experiment_ended_at'),
    ('ix_shot_updated_at', 'ix_experiment_updated_at'),
    ('ix_shotproperty_path_number', 'ix_experimentproperty_path_number'),
    ('ix_dataset_device_name', 'ix_dataset_facility_name'),
    ('ix_dataset_shot_id', 'ix_dataset_experiment_id'),
    ('ix_collection_device_name', 'ix_collection_facility_name'),
    ('ix_collection_shot_id', 'ix_collection_experiment_id'),
]

# (table, old constraint, new constraint), naming each table by its new name.
CONSTRAINTS = [
    ('facility', 'device_pkey', 'facility_pkey'),
    ('experiment', 'shot_pkey', 'experiment_pkey'),
    ('experiment', 'shot_device_name_fkey', 'experiment_facility_name_fkey'),
    ('experimentproperty', 'shotproperty_pkey', 'experimentproperty_pkey'),
    (
        'experimentproperty',
        'shotproperty_device_name_shot_fkey',
        'experimentproperty_facility_name_experiment_fkey',
    ),
    (
        'dataset',
        'dataset_device_name_shot_id_fkey',
        'dataset_facility_name_experiment_id_fkey',
    ),
    (
        'collection',
        'collection_device_name_shot_id_fkey',
        'collection_facility_name_experiment_id_fkey',
    ),
    ('source', 'source_device_id_fkey', 'source_facility_id_fkey'),
]

SEQUENCES = [('device_id_seq', 'facility_id_seq')]

PROPERTY_COLUMNS = (
    '"position", path, is_group, value, number, unit, description, kind, dimension'
)


def _create_refresh(table: str, rows: str, facility_column: str, record_column: str) -> None:
    op.execute(f"""
        CREATE FUNCTION refresh_{rows}() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM {rows}
            WHERE ({facility_column}, {record_column}) = (NEW.{facility_column}, NEW.id);
            INSERT INTO {rows} ({facility_column}, {record_column}, {PROPERTY_COLUMNS})
            SELECT NEW.{facility_column}, NEW.id, p.*
            FROM scientific_properties(NEW.scientific_metadata) AS p;
            RETURN NULL;
        END
        $$
    """)
    op.execute(f"""
        CREATE TRIGGER refresh_{rows}
        AFTER INSERT OR UPDATE OF scientific_metadata ON {table}
        FOR EACH ROW EXECUTE FUNCTION refresh_{rows}()
    """)


def _drop_refresh(table: str, rows: str) -> None:
    op.execute(f'DROP TRIGGER refresh_{rows} ON {table}')
    op.execute(f'DROP FUNCTION refresh_{rows}()')


def _rename_coverage_keys(
    old: tuple[str, str, str, str], new: tuple[str, str, str, str]
) -> None:
    """Rename the keys of every dataset's coverage. Each tuple names the list of
    records, the list of ranges, and a range's two ends. Only the keys change:
    a key that is absent stays absent, and every value, null or an empty list
    included, is kept as it is."""
    records, ranges, start, end = old
    new_records, new_ranges, new_start, new_end = new

    def renamed(value: str, key: str, new_key: str) -> str:
        return f"""(
            ({value} - '{key}')
            || CASE WHEN {value} ? '{key}'
                    THEN jsonb_build_object('{new_key}', {value} -> '{key}')
                    ELSE '{{}}' END
        )"""

    each_range = renamed(renamed('r', start, new_start), end, new_end)
    op.execute(f"""
        UPDATE dataset
        SET applies_to = {renamed("applies_to", records, new_records)}
            - '{ranges}'
            || CASE WHEN jsonb_typeof(applies_to -> '{ranges}') = 'array'
                    THEN jsonb_build_object('{new_ranges}', COALESCE((
                        SELECT jsonb_agg({each_range} ORDER BY i)
                        FROM jsonb_array_elements(applies_to -> '{ranges}')
                            WITH ORDINALITY AS t (r, i)
                    ), '[]'))
                    WHEN applies_to ? '{ranges}'
                    THEN jsonb_build_object('{new_ranges}', applies_to -> '{ranges}')
                    ELSE '{{}}' END
        WHERE jsonb_typeof(applies_to) = 'object'
    """)


OLD_COVERAGE = ('shots', 'shot_ranges', 'from_shot', 'to_shot')
NEW_COVERAGE = (
    'experiments', 'experiment_ranges', 'from_experiment', 'to_experiment'
)


def upgrade() -> None:
    """Upgrade schema."""
    _drop_refresh('shot', 'shotproperty')
    for old, new in TABLES:
        op.rename_table(old, new)
    for table, old, new in COLUMNS:
        op.alter_column(table, old, new_column_name=new)
    for old, new in INDEXES:
        op.execute(f'ALTER INDEX {old} RENAME TO {new}')
    for table, old, new in CONSTRAINTS:
        op.execute(f'ALTER TABLE {table} RENAME CONSTRAINT {old} TO {new}')
    for old, new in SEQUENCES:
        op.execute(f'ALTER SEQUENCE {old} RENAME TO {new}')
    _create_refresh('experiment', 'experimentproperty', 'facility_name', 'experiment')
    _rename_coverage_keys(OLD_COVERAGE, NEW_COVERAGE)
    op.add_column(
        'facility',
        sa.Column(
            'experiment_label',
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
            server_default='shot',
        ),
    )
    op.alter_column('facility', 'experiment_label', server_default=None)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('facility', 'experiment_label')
    _rename_coverage_keys(NEW_COVERAGE, OLD_COVERAGE)
    _drop_refresh('experiment', 'experimentproperty')
    for old, new in SEQUENCES:
        op.execute(f'ALTER SEQUENCE {new} RENAME TO {old}')
    for table, old, new in CONSTRAINTS:
        op.execute(f'ALTER TABLE {table} RENAME CONSTRAINT {new} TO {old}')
    for old, new in INDEXES:
        op.execute(f'ALTER INDEX {new} RENAME TO {old}')
    for table, old, new in COLUMNS:
        op.alter_column(table, new, new_column_name=old)
    for old, new in TABLES:
        op.rename_table(new, old)
    _create_refresh('shot', 'shotproperty', 'device_name', 'shot')
