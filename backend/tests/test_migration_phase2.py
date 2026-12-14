import os
import subprocess
import sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

def test_initial_migration(tmp_path):
    url = "sqlite:///" + str(tmp_path / "synthetic.db")
    env = dict(os.environ, APP_ENV="test", DATABASE_URL=url, BOOTSTRAP_ADMIN_EMAIL="", BOOTSTRAP_ADMIN_PASSWORD="")
    backend = Path(__file__).resolve().parents[1]
    command = [sys.executable, "-m", "alembic", "-c", "alembic.ini"]
    subprocess.run(command + ["upgrade", "head"], cwd=backend, env=env, check=True)
    engine = create_engine(url)
    try:
        assert set(inspect(engine).get_table_names()) == {"alembic_version", "customers", "vendors", "items", "invoice_sequences", "invoices", "invoice_lines", "users", "leads"}
        assert inspect(engine).get_foreign_keys("invoice_lines")[0]["referred_table"] == "invoices"
        result = subprocess.run(command + ["downgrade", "base"], cwd=backend, env=env, capture_output=True, text=True)
        assert result.returncode != 0
        assert "Destructive baseline downgrade disabled" in result.stderr
        assert "invoices" in inspect(engine).get_table_names()
    finally:
        engine.dispose()
