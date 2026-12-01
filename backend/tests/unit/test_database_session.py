"""Tests du cycle de vie des sessions SQLAlchemy."""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session

import app.db.session as database_session


def test_get_db_closes_the_session(monkeypatch) -> None:
    session = MagicMock(spec=Session)
    monkeypatch.setattr(database_session, "SessionLocal", lambda: session)

    generator = database_session.get_db()

    assert next(generator) is session
    with pytest.raises(StopIteration):
        next(generator)

    session.close.assert_called_once()
