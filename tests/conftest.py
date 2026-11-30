"""Test fixtures.

Tests run against SQLite by default so they need no services. Set
TEST_DATABASE_URL to a Postgres URL that Liquibase has already migrated to run
the same tests against the real schema (CI does this).
"""

import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.main import app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "sqlite://")


@pytest.fixture()
def client():
    is_sqlite = TEST_DATABASE_URL.startswith("sqlite")
    kwargs = {}
    if is_sqlite:
        kwargs = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    engine = create_engine(TEST_DATABASE_URL, **kwargs)
    if is_sqlite:
        # Liquibase owns the Postgres schema; SQLite gets an equivalent one from the models.
        Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    if is_sqlite:
        Base.metadata.drop_all(engine)
    else:
        with engine.begin() as conn:
            conn.execute(text("TRUNCATE transactions, members RESTART IDENTITY CASCADE"))
    engine.dispose()


@pytest.fixture()
def member(client):
    resp = client.post("/members", json={"full_name": "Test Member", "phone": "+254700000099"})
    assert resp.status_code == 201
    return resp.json()
