import os
import pytest

from app import create_app, db


@pytest.fixture()
def app():
    os.environ.setdefault("VOBA_SHOP_SECRET", "test-secret")
    os.environ.setdefault("VOBA_SHOP_DB_URI", "sqlite:///:memory:")
    os.environ.setdefault("VOBA_SHOP_CONFIG", "testing")

    app = create_app("testing")

    with app.app_context():
        db.create_all()

    yield app


@pytest.fixture()
def client(app):
    return app.test_client()
