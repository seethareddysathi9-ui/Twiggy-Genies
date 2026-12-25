"""
Database engine and session factory.
Uses pg8000 for PostgreSQL connections.
"""

import os
import ssl

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from sqlalchemy.pool import NullPool

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

if DATABASE_URL:
    url = make_url(DATABASE_URL)

    # Convert the driver to pg8000.
    if url.drivername in ("postgresql", "postgresql+psycopg"):
        url = url.set(drivername="postgresql+pg8000")

    # Remove psycopg-specific query parameters.
    query = dict(url.query)
    query.pop("sslmode", None)
    query.pop("channel_binding", None)
    url = url.set(query=query)

    DATABASE_URL = url

    if url.drivername.startswith("postgresql"):
        connect_args = {
            "ssl_context": ssl.create_default_context()
        }
    else:
        connect_args = {
            "check_same_thread": False
        }

else:
    db_path = os.path.abspath(
        os.path.join(
            os.path.dirname(__file__),
            "..",
            "twiggy_local.db"
        )
    )

    DATABASE_URL = f"sqlite:///{db_path}"

    connect_args = {
        "check_same_thread": False
    }

    print("[db] DATABASE_URL not set — using SQLite fallback.")


# Temporarily disable connection pooling
# to diagnose Neon connection interruptions.

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
    echo=False,
    poolclass=NullPool
)


SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()