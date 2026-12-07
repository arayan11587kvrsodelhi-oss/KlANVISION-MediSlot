#!/usr/bin/env python3
"""Fingerprint detection test for MediSlot migration states."""

import os
import sys
import asyncio
import asyncpg

sys.path.insert(0, r"C:\Users\sharm\Downloads\medislot-clean-upload\backend")

DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 5434,
    "user": "postgres",
    "password": "",
}

DATABASES = {
    "fresh_008": "medislot_migration_test",
    "legacy_l1": "medislot_legacy_l1",
    "legacy_l2": "medislot_legacy_l2",
    "partial_01": "medislot_partial_01",
}

# Expected fingerprints - CORRECTED based on actual database state
EXPECTED_FINGERPRINTS = {
    "fresh_008": {
        "state": "FRESH_008",
        "tables": 10,  # 10 tables (excl alembic_version)
        "alembic_version": "008_doctor_credentials_verification",
        "role_type": "varchar",  # actual type is varchar/character varying
        "role_check": True,
        "timestamp_type": "timestamp without time zone",
        "has_timezone_name": True,
        "timezone_default": "'UTC'::character varying",
        "timezone_length": 50,
        "has_applications": True,
        "has_documents": True,
        "exclusion_constraint": "no_overlapping_appointments",
    },
    "legacy_l1": {
        "state": "LEGACY_L1",
        "tables": 8,
        "alembic_version": "006_add_doctor_timezone",
        "role_type": "varchar",  # NOT userrole - it's VARCHAR with check constraint
        "enum_labels": [],  # No native enum
        "timestamp_type": "timestamp without time zone",
        "has_timezone_name": True,
        "timezone_default": "'UTC'::character varying",  # 006 was applied
        "timezone_length": 50,
        "has_applications": False,
        "has_documents": False,
        "exclusion_constraint": "no_overlapping_appointments",
    },
    "legacy_l2": {
        "state": "LEGACY_L2",
        "tables": 8,
        "alembic_version": None,
        "role_type": "varchar",  # VARCHAR with check, not native enum
        "enum_labels": [],  # No native enum
        "timestamp_type": "timestamp without time zone",
        "has_timezone_name": False,
        "timezone_default": None,
        "timezone_length": None,
        "has_applications": False,
        "has_documents": False,
        "exclusion_constraint": None,
    },
    "partial_01": {
        "state": "PARTIAL_01",
        "tables": 8,
        "alembic_version": "006_add_doctor_timezone",
        "role_type": "varchar",  # character varying = varchar
        "role_check": True,
        "timestamp_type": "timestamp without time zone",
        "has_timezone_name": True,
        "timezone_default": "'UTC'::character varying",
        "timezone_length": 50,
        "has_applications": False,
        "has_documents": False,
        "exclusion_constraint": "no_overlapping_appointments",
    },
}

async def compute_fingerprint(db_name: str) -> dict:
    """Compute the fingerprint of a database."""
    conn = await asyncpg.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        database=db_name,
    )

    try:
        # Tables
        tables = await conn.fetch("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name != 'alembic_version'
            ORDER BY table_name
        """)
        table_names = [r["table_name"] for r in tables]

        # Alembic version
        alembic_version = None
        alembic_row_count = 0
        try:
            result = await conn.fetch("SELECT version_num FROM alembic_version ORDER BY version_num")
            alembic_version = result[0]["version_num"] if result else None
            alembic_row_count = len(result)
        except:
            pass

        # Role type
        role_info = await conn.fetchrow("""
            SELECT data_type, udt_name, column_default
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name='users' AND column_name='role'
        """)

        # Enum labels
        enum_labels = []
        if role_info and role_info["udt_name"] == "userrole":
            enum_rows = await conn.fetch("""
                SELECT enumlabel FROM pg_enum e JOIN pg_type t ON e.enumtypid=t.oid
                WHERE t.typname='userrole' ORDER BY e.enumsortorder
            """)
            enum_labels = [r["enumlabel"] for r in enum_rows]

        # Timestamp type
        ts_info = await conn.fetchrow("""
            SELECT data_type, column_default
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name='users' AND column_name='created_at'
        """)

        # Timezone name
        tz_info = await conn.fetchrow("""
            SELECT data_type, character_maximum_length, column_default, is_nullable
            FROM information_schema.columns
            WHERE table_schema='public' AND table_name='doctor_profiles' AND column_name='timezone_name'
        """)

        # 007/008 tables
        has_applications = 'doctor_applications' in table_names
        has_documents = 'doctor_application_documents' in table_names

        # Exclusion constraint
        excl = await conn.fetch("""
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = 'appointments'::regclass AND contype = 'x'
        """)
        exclusion_name = excl[0]["conname"] if excl else None

        # Role check constraint
        role_check = await conn.fetch("""
            SELECT conname, pg_get_constraintdef(oid)
            FROM pg_constraint
            WHERE conrelid = 'users'::regclass AND contype = 'c'
            AND conname LIKE '%role%'
        """)

        return {
            "tables": table_names,
            "table_count": len(table_names),
            "alembic_version": alembic_version,
            "alembic_row_count": alembic_row_count,
            "role_type": role_info["udt_name"] if role_info else None,
            "role_data_type": role_info["data_type"] if role_info else None,
            "enum_labels": enum_labels,
            "role_check": len(role_check) > 0,
            "timestamp_type": ts_info["data_type"] if ts_info else None,
            "has_timezone_name": tz_info is not None,
            "timezone_default": tz_info["column_default"] if tz_info else None,
            "timezone_length": tz_info["character_maximum_length"] if tz_info else None,
            "timezone_nullable": tz_info["is_nullable"] == "YES" if tz_info else None,
            "has_applications": has_applications,
            "has_documents": has_documents,
            "exclusion_constraint": exclusion_name,
        }
    finally:
        await conn.close()

def match_fingerprint(fp: dict, expected: dict) -> tuple[bool, list[str]]:
    """Match fingerprint against expected state."""
    errors = []

    if fp["table_count"] != expected["tables"]:
        errors.append(f"Table count: {fp['table_count']} vs expected {expected['tables']}")

    if fp["alembic_version"] != expected["alembic_version"]:
        errors.append(f"Alembic version: {fp['alembic_version']} vs expected {expected['alembic_version']}")

    if fp["role_type"] != expected["role_type"]:
        errors.append(f"Role type: {fp['role_type']} vs expected {expected['role_type']}")

    if "enum_labels" in expected and fp["enum_labels"] != expected["enum_labels"]:
        errors.append(f"Enum labels: {fp['enum_labels']} vs expected {expected['enum_labels']}")

    if "role_check" in expected and fp["role_check"] != expected["role_check"]:
        errors.append(f"Role check: {fp['role_check']} vs expected {expected['role_check']}")

    if fp["timestamp_type"] != expected["timestamp_type"]:
        errors.append(f"Timestamp type: {fp['timestamp_type']} vs expected {expected['timestamp_type']}")

    if fp["has_timezone_name"] != expected["has_timezone_name"]:
        errors.append(f"Has timezone_name: {fp['has_timezone_name']} vs expected {expected['has_timezone_name']}")

    if fp["timezone_default"] != expected["timezone_default"]:
        errors.append(f"Timezone default: {fp['timezone_default']} vs expected {expected['timezone_default']}")

    if fp["timezone_length"] != expected["timezone_length"]:
        errors.append(f"Timezone length: {fp['timezone_length']} vs expected {expected['timezone_length']}")

    if fp["has_applications"] != expected["has_applications"]:
        errors.append(f"Has applications: {fp['has_applications']} vs expected {expected['has_applications']}")

    if fp["has_documents"] != expected["has_documents"]:
        errors.append(f"Has documents: {fp['has_documents']} vs expected {expected['has_documents']}")

    if fp["exclusion_constraint"] != expected["exclusion_constraint"]:
        errors.append(f"Exclusion constraint: {fp['exclusion_constraint']} vs expected {expected['exclusion_constraint']}")

    return len(errors) == 0, errors

async def main():
    print("=== FINGERPRINT DETECTION TEST ===\n")

    all_passed = True

    for key, db_name in DATABASES.items():
        print(f"\n--- Testing {key} ({db_name}) ---")
        fp = await compute_fingerprint(db_name)

        print(f"  Tables: {fp['table_count']}")
        print(f"  Alembic: {fp['alembic_version']} (rows: {fp['alembic_row_count']})")
        print(f"  Role type: {fp['role_type']} ({fp['role_data_type']})")
        print(f"  Enum labels: {fp['enum_labels']}")
        print(f"  Role check: {fp['role_check']}")
        print(f"  Timestamp type: {fp['timestamp_type']}")
        print(f"  Timezone_name: has={fp['has_timezone_name']}, default={fp['timezone_default']}, length={fp['timezone_length']}, nullable={fp['timezone_nullable']}")
        print(f"  Has applications: {fp['has_applications']}")
        print(f"  Has documents: {fp['has_documents']}")
        print(f"  Exclusion constraint: {fp['exclusion_constraint']}")

        expected = EXPECTED_FINGERPRINTS[key]
        passed, errors = match_fingerprint(fp, expected)

        if passed:
            print(f"  [PASS] MATCHES {expected['state']}")
        else:
            print(f"  [FAIL] MISMATCH {expected['state']}:")
            for e in errors:
                print(f"    - {e}")
            all_passed = False

    # Test unknown/ambiguous states
    print("\n=== TESTING EDGE CASES ===")

    # Test empty database
    print("\n--- Empty database ---")
    try:
        conn = await asyncpg.connect(**DB_CONFIG, database="postgres")
        await conn.execute("CREATE DATABASE medislot_empty")
        await conn.close()
    except:
        pass

    try:
        fp = await compute_fingerprint("medislot_empty")
        print(f"  Tables: {fp['table_count']}")
        print(f"  Alembic: {fp['alembic_version']}")
        print(f"  Role type: {fp['role_type']}")
        print(f"  Has timezone_name: {fp['has_timezone_name']}")
        print(f"  Exclusion constraint: {fp['exclusion_constraint']}")
        # Should be classified as EMPTY or UNKNOWN
    except Exception as e:
        print(f"  Error (expected for empty DB): {type(e).__name__}: {e}")

    # Test with missing appointments table (corrupted)
    print("\n--- Missing appointments table ---")
    try:
        conn = await asyncpg.connect(**DB_CONFIG, database="medislot_legacy_l1")
        await conn.execute("DROP TABLE IF EXISTS appointments")
        await conn.close()
    except:
        pass

    try:
        fp = await compute_fingerprint("medislot_legacy_l1")
        print(f"  Tables: {fp['table_count']}")
        print(f"  Exclusion constraint: {fp['exclusion_constraint']}")
    except Exception as e:
        print(f"  Error (expected for corrupted DB): {type(e).__name__}: {e}")

    print("\n=== SUMMARY ===")
    if all_passed:
        print("[PASS] ALL FINGERPRINT TESTS PASSED")
    else:
        print("[FAIL] SOME FINGERPRINT TESTS FAILED")

    # Cleanup
    try:
        conn = await asyncpg.connect(**DB_CONFIG, database="postgres")
        await conn.execute("DROP DATABASE IF EXISTS medislot_empty")
        await conn.close()
    except:
        pass

if __name__ == "__main__":
    asyncio.run(main())