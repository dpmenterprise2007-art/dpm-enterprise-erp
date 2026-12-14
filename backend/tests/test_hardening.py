from types import SimpleNamespace
import pytest
from sqlalchemy import create_engine
from app.hardening import validate_runtime, database_ready

def config(**overrides):
    values = dict(app_env="production", jwt_secret_key="synthetic-test-only-0123456789-ABCDEFGHIJKLMNOPQRSTUVWXYZ", jwt_algorithm="HS256", database_url="postgresql://localhost/synthetic", bootstrap_admin_password="")
    values.update(overrides)
    return SimpleNamespace(**values)

def test_reject_default_secret():
    with pytest.raises(RuntimeError):
        validate_runtime(config(jwt_secret_key="CHANGE-ME"))

def test_reject_production_sqlite():
    with pytest.raises(RuntimeError):
        validate_runtime(config(database_url="sqlite:///:memory:"))

def test_reject_short_bootstrap_password():
    with pytest.raises(RuntimeError):
        validate_runtime(config(bootstrap_admin_password="short"))

def test_valid_configuration():
    validate_runtime(config())

def test_synthetic_database_ready():
    engine = create_engine("sqlite:///:memory:")
    try:
        assert database_ready(engine)
    finally:
        engine.dispose()

def test_unavailable_database():
    class Unavailable:
        def connect(self):
            raise RuntimeError("synthetic failure")
    assert not database_ready(Unavailable())
