from sqlalchemy.orm import configure_mappers

import app.infrastructure.models  # noqa: F401


def test_orm_mappers_are_valid() -> None:
    """Verify all SQLAlchemy ORM models and relationships configure without errors."""
    configure_mappers()
