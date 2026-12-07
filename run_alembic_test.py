import os
import sys

# Set test environment variables
os.environ["ALEMBIC_TEST_MODE"] = "1"
os.environ["ALEMBIC_TEST_DATABASE_KIND"] = "migration"
os.environ["ALEMBIC_TEST_DATABASE_URL"] = "postgresql+asyncpg://postgres@127.0.0.1:5434/medislot_fresh"
os.environ["PGTEST_DISPOSABLE_CONFIRM"] = "YES"

# Add backend to path
sys.path.insert(0, r"C:\Users\sharm\Downloads\medislot-clean-upload\backend")

# Change to backend directory
os.chdir(r"C:\Users\sharm\Downloads\medislot-clean-upload\backend")

from alembic.config import Config
from alembic import command

alembic_cfg = Config("alembic_test.ini")
command.upgrade(alembic_cfg, "head")
print("Alembic upgrade completed successfully")