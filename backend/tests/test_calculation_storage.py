from pathlib import Path
from unittest.mock import Mock

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from app.models.holding import Holding
from app.models.thesis import Thesis
from app.services.monitoring_guard import ThesisSnapshot
from app.sqlite_dev_compat import ensure_sqlite_dev_compatibility


def test_reuse_rules_only_for_unchanged_text_and_schema(monkeypatch):
    from app.services import calculation_rules as rules

    fields = ("Demand matters.", None, "I exit if annual orders fall below $1 million.")
    stored = rules.compile_rules(fields)
    parser = Mock(wraps=rules._test)
    monkeypatch.setattr(rules, "_test", parser)
    assert rules.load_rules(fields, stored)["break1"].threshold == 1000000
    parser.assert_not_called()
    assert rules.load_rules((*fields[:2], "Orders below $10."), stored)["break1"].threshold == 10
    for broken in (None, dict(stored, version=-1), dict(stored, rules={})):
        assert rules.load_rules(fields, broken)["break1"].threshold == 1000000


async def test_compilation_tracks_only_written_fields_and_rejects_stale_checks(db, test_user, monkeypatch):
    from app.services import calculation_rules

    compile_rules = calculation_rules.compile_rules
    compiler = Mock(wraps=compile_rules)
    monkeypatch.setattr(calculation_rules, "compile_rules", compiler)
    holding = Holding(user_id=test_user.id, ticker="TEST", name="Example", quantity=1, average_cost_basis=1)
    thesis = Thesis(user_id=test_user.id, holding=holding, why_own_it="Demand is growing.",
                    what_would_change_my_mind="I exit if annual sales fall below $5 million.",
                    interpretation={"calculation_rules": {"forged": True}})
    db.add(thesis)
    await db.commit()
    await db.refresh(thesis)
    assert thesis.calculation_rules == compile_rules(
        (thesis.why_own_it, None, thesis.what_would_change_my_mind)
    )
    assert compiler.call_count == 1
    thesis.interpretation = None
    thesis.health_score = 55
    await db.commit()
    assert compiler.call_count == 1

    for field, text in (("why_own_it", "Earnings are improving."),
                        ("must_remain_true", "Annual sales should exceed $10 million."),
                        ("what_would_change_my_mind", None)):
        before = ThesisSnapshot.capture(thesis)
        compiler.reset_mock()
        setattr(thesis, field, text)
        await db.commit()
        written = (thesis.why_own_it, thesis.must_remain_true, thesis.what_would_change_my_mind)
        compiler.assert_called_once_with(written)
        await db.refresh(thesis)
        assert thesis.calculation_rules == compile_rules(written)
        assert await before.lock_current(db, holding.id) is None

    # A recompile can invalidate an in-flight check without changing the written text.
    snapshot = ThesisSnapshot.capture(thesis)
    assert snapshot.calculation_rules is not thesis.calculation_rules
    assert await snapshot.lock_current(db, holding.id) is not None
    thesis.calculation_rules = {"version": -1}
    await db.commit()
    assert await snapshot.lock_current(db, holding.id) is None


def test_migration_and_unversioned_sqlite_keep_existing_cases():
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    revision = scripts.get_revision("20270101_calculation_rules").module
    with sa.create_engine("sqlite://").begin() as conn, Operations.context(MigrationContext.configure(conn)):
        conn.exec_driver_sql("CREATE TABLE theses (why_own_it TEXT)")
        conn.exec_driver_sql("INSERT INTO theses VALUES ('Original thesis')")
        revision.upgrade()
        assert conn.exec_driver_sql("SELECT why_own_it, calculation_rules FROM theses").one() == (
            "Original thesis", None,
        )
        revision.downgrade()
        assert conn.exec_driver_sql("SELECT * FROM theses").one() == ("Original thesis",)
        ensure_sqlite_dev_compatibility(conn)
        conn.exec_driver_sql("UPDATE theses SET calculation_rules = '{}'")
        revision.upgrade()
        ensure_sqlite_dev_compatibility(conn)
        assert conn.exec_driver_sql("SELECT calculation_rules FROM theses").scalar_one() == "{}"
