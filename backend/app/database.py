import os
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./pharmamesh.db")
_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_args)

if DATABASE_URL.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema(target_engine=engine) -> None:
    """Create missing tables and apply safe additive migrations on existing SQLite databases."""
    Base.metadata.create_all(bind=target_engine)
    inspector = inspect(target_engine)
    tables = set(inspector.get_table_names())
    if "sales" in tables:
        cols = {c["name"] for c in inspector.get_columns("sales")}
        if "rx_reference" not in cols:
            with target_engine.begin() as conn:
                conn.execute(text("ALTER TABLE sales ADD COLUMN rx_reference VARCHAR(80)"))
    if "store_accounts" in tables:
        cols = {c["name"] for c in inspector.get_columns("store_accounts")}
        with target_engine.begin() as conn:
            if "email" not in cols:
                conn.execute(text("ALTER TABLE store_accounts ADD COLUMN email VARCHAR(160)"))
                conn.execute(text(
                    "UPDATE store_accounts SET email = 'store' || store_id || '@pharmamesh.local' WHERE email IS NULL"
                ))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_store_accounts_email ON store_accounts (email)"))
            if "email_verified" not in cols:
                conn.execute(text("ALTER TABLE store_accounts ADD COLUMN email_verified BOOLEAN DEFAULT 0 NOT NULL"))
            if "is_active" not in cols:
                conn.execute(text("ALTER TABLE store_accounts ADD COLUMN is_active BOOLEAN DEFAULT 1 NOT NULL"))
            if "pending_email" not in cols:
                conn.execute(text("ALTER TABLE store_accounts ADD COLUMN pending_email VARCHAR(160)"))
            if "must_change_password" not in cols:
                conn.execute(text("ALTER TABLE store_accounts ADD COLUMN must_change_password BOOLEAN DEFAULT 0 NOT NULL"))


def begin_write(db: Session) -> None:
    """Acquire an immediate write lock on SQLite when starting a write transaction."""
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "sqlite" and not db.in_transaction():
        db.execute(text("BEGIN IMMEDIATE"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
