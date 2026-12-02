from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine


def build_engine(url: str) -> Engine:
    options = {"check_same_thread": False, "timeout": 5} if url.startswith("sqlite:") else {}
    engine = create_engine(url, connect_args=options, pool_pre_ping=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine

