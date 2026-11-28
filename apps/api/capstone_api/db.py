from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from .config import settings


@lru_cache
def engine():
    return create_engine(
        settings().db_url, pool_pre_ping=True, pool_size=5, max_overflow=8,
        hide_parameters=True, connect_args={"connect_timeout": 5},
    )


def session() -> Session:
    return sessionmaker(bind=engine(), expire_on_commit=False)()


def db_dependency() -> Iterator[Session]:
    with session() as db:
        yield db

