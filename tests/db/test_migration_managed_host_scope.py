"""Check nullable legacy hosts and paired managed scope through migration."""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command

from omnigent.db.utils import _build_alembic_config, clear_engine_cache


def test_managed_host_scope_upgrade_preserves_legacy_rows_and_round_trips(tmp_path: Path) -> None:
    uri = f"sqlite:///{tmp_path / 'host-scope.db'}"
    engine = sa.create_engine(uri)
    cfg = _build_alembic_config(uri)
    try:
        with engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "gb1b2c3d4e5f")
            connection.execute(
                sa.text(
                    "INSERT INTO hosts "
                    "(workspace_id, host_id, user_id, name, status, created_at, updated_at) "
                    "VALUES (0, :host, 'owner', 'legacy', 1, 1, 1)"
                ),
                {"host": bytes.fromhex("a" * 32)},
            )
            command.upgrade(cfg, "gc1b2c3d4e5f")
        with engine.connect() as connection:
            assert connection.execute(
                sa.text("SELECT scope_session_id, scope_agent_name FROM hosts")
            ).one() == (None, None)
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
            connection.execute(sa.text("UPDATE hosts SET scope_agent_name='review-agent'"))
        with engine.begin() as connection:
            connection.execute(
                sa.text(
                    "UPDATE hosts SET scope_session_id=:scope, "
                    "scope_agent_name='review-agent', sandbox_provider='kubernetes'"
                ),
                {"scope": bytes.fromhex("b" * 32)},
            )
            cfg.attributes["connection"] = connection
            command.downgrade(cfg, "gb1b2c3d4e5f")
        assert "scope_session_id" not in {
            c["name"] for c in sa.inspect(engine).get_columns("hosts")
        }
        with engine.connect() as connection:
            assert connection.execute(sa.text("SELECT name FROM hosts")).scalar_one() == "legacy"
    finally:
        engine.dispose()
        clear_engine_cache()
