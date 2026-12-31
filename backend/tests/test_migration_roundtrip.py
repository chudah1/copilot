"""Test the real Alembic runner, including SQLite's implicit bootstrap transaction."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from app.config import settings


def test_upgrade_retains_version_and_is_repeatable(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    # Loading alembic.ini would replace the test process's logging configuration.
    config = Config()
    config.set_main_option("script_location", str(root / "alembic"))
    path = tmp_path / "isolated.db"
    monkeypatch.setattr(settings, "database_url", f"sqlite+aiosqlite:///{path}")
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    command.downgrade(config, "20261226_decision_metrics")
    command.upgrade(config, "head")
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        assert conn.scalar(text("SELECT version_num FROM alembic_version")) == ScriptDirectory.from_config(config).get_current_head()
        assert {"work_leases", "background_work", "email_outbox"} <= set(inspect(conn).get_table_names())
        assert "last_foreground_at" in {col["name"] for col in inspect(conn).get_columns("users")}
        assert {"return_metrics", "idea_followed_at", "follow_weeks", "idea_weeks", "save_weeks"} <= {
            col["name"] for col in inspect(conn).get_columns("activations")
        }
        assert "failed_at" in {col["name"] for col in inspect(conn).get_columns("research_follows")}
        for table in ("research_follows", "saved_research_ideas"):
            assert "next_check" in {col["name"] for col in inspect(conn).get_columns(table)}
    engine.dispose()
