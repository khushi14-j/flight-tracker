from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect

from app.db import Base, init_db, make_engine


def test_migrations_match_models(tmp_path):
    """Fails if someone changes app/models.py without adding an Alembic migration."""
    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    init_db(engine)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == [], f"models and migrations differ; run `alembic revision --autogenerate`: {diff}"
    assert "alembic_version" in inspect(engine).get_table_names()


def test_init_db_is_idempotent(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'm.db'}")
    init_db(engine)
    init_db(engine)  # second run: nothing to do, no error


def test_postgres_urls_use_psycopg3():
    from app.db import normalize_url

    assert normalize_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_url("postgresql://u:p@h/db?sslmode=require") == "postgresql+psycopg://u:p@h/db?sslmode=require"
    assert normalize_url("sqlite:///x.db") == "sqlite:///x.db"
