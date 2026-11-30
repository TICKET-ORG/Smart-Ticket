from functools import lru_cache
from typing import Annotated, Generator, Union

from fastapi import Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.mock.repository import DemoRepository
from app.services.repository import DatabaseRepository


@lru_cache(maxsize=1)
def _demo_repository() -> DemoRepository:
    return DemoRepository()


def get_repository(
    db: Session = Depends(get_db),
) -> Generator[Union[DemoRepository, DatabaseRepository], None, None]:
    """Return the active data repository.

    Uses ``DemoRepository`` when ``DEMO_MODE=true`` and ``DatabaseRepository``
    backed by SQLAlchemy (MySQL/SQLite) when ``DEMO_MODE=false``.
    """
    if settings.demo_mode:
        yield _demo_repository()
    else:
        yield DatabaseRepository(db)


RepositoryDep = Annotated[Union[DemoRepository, DatabaseRepository], Depends(get_repository)]
