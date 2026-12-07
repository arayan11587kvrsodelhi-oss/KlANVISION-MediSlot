import os
import sys
import asyncio
from alembic.config import Config
from alembic import command

# Set environment variables BEFORE importing app modules
os.environ["DATABASE_URL"] = "postgresql+asyncpg://postgres@127.0.0.1:5434/medislot_fresh"
os.environ["MIGRATION_DATABASE_URL"] = "postgresql+asyncpg://postgres@127.0.0.1:5434/medislot_fresh"

# Add backend to path
sys.path.insert(0, r"C:\Users\sharm\Downloads\medislot-clean-upload\backend")

# Run alembic
alembic_cfg = Config(r"C:\Users\sharm\Downloads\medislot-clean-upload\backend\alembic.ini")
command.upgrade(alembic_cfg, "head")
print("Alembic upgrade completed successfully")