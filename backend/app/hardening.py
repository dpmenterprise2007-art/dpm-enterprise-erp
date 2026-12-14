from sqlalchemy import text
from sqlalchemy.engine import make_url

def validate_runtime(settings):
    if settings.app_env.lower() in {"development", "test", "testing"}:
        return
    secret = settings.jwt_secret_key
    if len(secret) < 32 or secret.startswith("CHANGE-ME") or len(set(secret)) < 12:
        raise RuntimeError("Unsafe JWT configuration")
    if settings.jwt_algorithm != "HS256":
        raise RuntimeError("Unsupported JWT algorithm")
    if make_url(settings.database_url).get_backend_name() != "postgresql":
        raise RuntimeError("Persistent PostgreSQL required outside development/test")
    if settings.bootstrap_admin_password and len(settings.bootstrap_admin_password) < 12:
        raise RuntimeError("Unsafe bootstrap password")

def database_ready(engine):
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False
