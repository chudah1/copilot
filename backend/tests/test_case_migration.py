"""Upgrade a pre-constraint database without losing or reopening retired cases."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


@pytest.mark.parametrize("unversioned", [False, True])
def test_duplicate_cases_are_retained_but_only_one_can_stay_current(monkeypatch, unversioned):
    spec = spec_from_file_location("case_revision", Path(__file__).parents[1] / "alembic/versions/20261230_case_revision.py")
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with sa.create_engine("sqlite://").begin() as conn:
        execute = conn.exec_driver_sql
        execute("""CREATE TABLE theses (id INT PRIMARY KEY, holding_id INT, created_at DATE,
                   updated_at DATE, status TEXT, invalidated_at DATE, invalidation_reason TEXT)""")
        execute("""INSERT INTO theses VALUES
            (1,1,'2024-01-01','2024-03-01','active',NULL,NULL),
            (2,1,'2024-02-01','2024-02-01','needs_review',NULL,NULL),
            (3,1,'2024-04-01','2024-05-01','active','2024-05-01','sold'),
            (4,2,'2024-01-01','2024-01-01','draft',NULL,NULL)""")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        if unversioned:
            from app.sqlite_dev_compat import bootstrap_local_sqlite_alembic_head
            metadata = sa.MetaData()
            metadata.reflect(conn)
            assert bootstrap_local_sqlite_alembic_head(conn, metadata, "local_head")
        else:
            migration.upgrade()
        assert execute("SELECT status FROM theses ORDER BY id").scalars().all() == [
            "invalidated", "needs_review", "invalidated", "draft"]
        assert execute("SELECT invalidation_reason FROM theses WHERE id=3").scalar() == "sold"
        with pytest.raises(sa.exc.IntegrityError):
            execute("INSERT INTO theses (id,holding_id,status) VALUES (5,1,'active')")
        if not unversioned:
            migration.downgrade()
        assert execute("SELECT count(*) FROM theses").scalar() == 4
