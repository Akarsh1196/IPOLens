"""Engine + session helpers."""

from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import Base

_engines: dict[str, object] = {}


def get_engine():
    s = get_settings()
    key = str(s.db_path)
    if key not in _engines:
        s.ensure_dirs()
        engine = create_engine(f"sqlite:///{key}", connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):  # SQLite ignores foreign keys unless asked
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(engine)
        _add_missing_columns(engine)
        _engines[key] = engine
    return _engines[key]


def _add_missing_columns(engine) -> None:
    """Tiny migration: databases made by older versions lack newer nullable columns."""
    from sqlalchemy import text

    with engine.begin() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(ipo_details)"))}
        if cols and "source" not in cols:
            conn.execute(text("ALTER TABLE ipo_details ADD COLUMN source VARCHAR(100)"))


@contextmanager
def session_scope():
    """`with session_scope() as db:` -> commits on success, rolls back on error."""
    db: Session = sessionmaker(bind=get_engine(), expire_on_commit=False)()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def init_db() -> None:
    get_engine()
