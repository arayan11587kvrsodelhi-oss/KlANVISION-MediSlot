#!/usr/bin/env python3
"""State-aware preservation verifier for MediSlot migration."""

import os
import sys
import asyncio
import asyncpg
from dataclasses import dataclass
from typing import Dict, List, Set, Any, Optional, Tuple

sys.path.insert(0, r"C:\Users\sharm\Downloads\medislot-clean-upload\backend")

DB_CONFIG = {
    "host": "127.0.0.1",
    "port": 5434,
    "user": "postgres",
    "password": "",
}

@dataclass
class VerificationResult:
    category: str
    table: str
    pk: Optional[str]
    passed: bool
    details: str

async def get_table_pk(conn: asyncpg.Connection, table: str) -> Optional[str]:
    """Get primary key column name for a table."""
    try:
        result = await conn.fetchrow("""
            SELECT kcu.column_name
            FROM information_schema.table_constraints tc
            JOIN information_schema.key_column_usage kcu
                ON tc.constraint_name = kcu.constraint_name
            WHERE tc.table_schema = 'public'
                AND tc.table_name = $1
                AND tc.constraint_type = 'PRIMARY KEY'
        """, table)
        return result["column_name"] if result else None
    except:
        return None

async def table_exists(conn: asyncpg.Connection, table: str) -> bool:
    """Check if table exists."""
    result = await conn.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = $1
        )
    """, table)
    return result

async def column_exists(conn: asyncpg.Connection, table: str, column: str) -> bool:
    """Check if column exists in table."""
    result = await conn.fetchval("""
        SELECT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = $1 AND column_name = $2
        )
    """, table, column)
    return result

async def get_row_count(conn: asyncpg.Connection, table: str) -> int:
    """Get row count for a table."""
    try:
        return await conn.fetchval(f"SELECT count(*) FROM {table}")
    except:
        return -1

async def get_pk_values(conn: asyncpg.Connection, table: str, pk_col: str) -> Set:
    """Get all primary key values for a table."""
    try:
        rows = await conn.fetch(f"SELECT {pk_col} FROM {table}")
        return {r[pk_col] for r in rows}
    except:
        return set()

async def verify_pk_preservation(pre_conn, post_conn, tables: List[str]) -> List[VerificationResult]:
    """Verify primary key preservation for common tables."""
    results = []
    for table in tables:
        if not await table_exists(pre_conn, table) or not await table_exists(post_conn, table):
            results.append(VerificationResult(
                "pk_preservation", table, None, False, "Table missing in one state"
            ))
            continue

        pk_col = await get_table_pk(pre_conn, table)
        if not pk_col:
            results.append(VerificationResult(
                "pk_preservation", table, None, False, "No primary key found"
            ))
            continue

        pre_pks = await get_pk_values(pre_conn, table, pk_col)
        post_pks = await get_pk_values(post_conn, table, pk_col)

        missing = pre_pks - post_pks
        extra = post_pks - pre_pks

        passed = len(missing) == 0 and len(extra) == 0
        details = f"PK: {pk_col}, Pre: {len(pre_pks)}, Post: {len(post_pks)}"
        if missing:
            details += f", Missing: {missing}"
        if extra:
            details += f", Extra: {extra}"

        results.append(VerificationResult(
            "pk_preservation", table, pk_col, passed, details
        ))
    return results

async def verify_row_counts(pre_conn, post_conn, tables: List[str]) -> List[VerificationResult]:
    """Verify row counts for common tables."""
    results = []
    for table in tables:
        if not await table_exists(pre_conn, table) or not await table_exists(post_conn, table):
            results.append(VerificationResult(
                "row_count", table, None, False, "Table missing in one state"
            ))
            continue

        pre_cnt = await get_row_count(pre_conn, table)
        post_cnt = await get_row_count(post_conn, table)

        passed = pre_cnt == post_cnt
        details = f"Pre: {pre_cnt}, Post: {post_cnt}"

        results.append(VerificationResult(
            "row_count", table, None, passed, details
        ))
    return results

async def verify_role_mapping(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify user role mapping (lowercase -> uppercase enum labels)."""
    results = []
    if not await table_exists(pre_conn, "users") or not await table_exists(post_conn, "users"):
        return results

    pre_roles = {}
    try:
        rows = await pre_conn.fetch("SELECT id, role FROM users")
        pre_roles = {r["id"]: r["role"] for r in rows}
    except:
        pass

    post_roles = {}
    try:
        rows = await post_conn.fetch("SELECT id, role FROM users")
        post_roles = {r["id"]: r["role"] for r in rows}
    except:
        pass

    for uid, pre_role in pre_roles.items():
        expected = pre_role.upper() if isinstance(pre_role, str) else str(pre_role).upper()
        actual = post_roles.get(uid)
        passed = actual == expected
        details = f"Pre: {pre_role}, Expected: {expected}, Actual: {actual}"
        results.append(VerificationResult(
            "role_mapping", "users", str(uid), passed, details
        ))
    return results

async def verify_appt_instants(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify appointment UTC instants preserved exactly."""
    results = []
    if not await table_exists(pre_conn, "appointments") or not await table_exists(post_conn, "appointments"):
        return results

    pre_instants = {}
    try:
        rows = await pre_conn.fetch("SELECT id, starts_at, ends_at FROM appointments")
        pre_instants = {r["id"]: (r["starts_at"], r["ends_at"]) for r in rows}
    except:
        pass

    post_instants = {}
    try:
        rows = await post_conn.fetch("SELECT id, starts_at, ends_at FROM appointments")
        post_instants = {r["id"]: (r["starts_at"], r["ends_at"]) for r in rows}
    except:
        pass

    for aid, (pre_s, pre_e) in pre_instants.items():
        post_s, post_e = post_instants.get(aid, (None, None))
        passed = (pre_s == post_s) and (pre_e == post_e)
        details = f"Start: {pre_s} -> {post_s}, End: {pre_e} -> {post_e}"
        results.append(VerificationResult(
            "appt_instants", "appointments", str(aid), passed, details
        ))
    return results

async def verify_appt_calendar_dates(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify appointment calendar dates match starts_at + doctor timezone."""
    results = []
    if not await table_exists(pre_conn, "appointments") or not await table_exists(post_conn, "appointments"):
        return results

    # Only verify if doctor timezone data exists in both
    has_tz_pre = await column_exists(pre_conn, "doctor_profiles", "timezone_name")
    has_tz_post = await column_exists(post_conn, "doctor_profiles", "timezone_name")

    if not has_tz_pre or not has_tz_post:
        results.append(VerificationResult(
            "appt_calendar_date", "appointments", None, False,
            "Doctor timezone column missing in one state - cannot verify"
        ))
        return results

    try:
        rows = await pre_conn.fetch("""
            SELECT a.id, a.starts_at, d.timezone_name, a.date as legacy_date
            FROM appointments a
            JOIN doctor_profiles d ON a.doctor_id = d.id
        """)

        for row in rows:
            aid = row["id"]
            starts_at = row["starts_at"]
            tz_name = row["timezone_name"]
            legacy_date = row["legacy_date"]

            if tz_name and starts_at:
                try:
                    expected_date = starts_at.astimezone(
                        __import__('zoneinfo').ZoneInfo(tz_name)
                    ).date()
                except:
                    # Invalid timezone - skip
                    continue

                actual_date = await post_conn.fetchval(
                    "SELECT date FROM appointments WHERE id = $1", aid
                )

                passed = expected_date == actual_date
                details = f"Expected: {expected_date}, Actual: {actual_date}, TZ: {tz_name}"
                results.append(VerificationResult(
                    "appt_calendar_date", "appointments", str(aid), passed, details
                ))
    except Exception as e:
        results.append(VerificationResult(
            "appt_calendar_date", "appointments", None, False, f"Error: {e}"
        ))
    return results

async def verify_previous_slot_date(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify previous_slot_date preserved (kept as TSTZ, not converted)."""
    results = []
    if not await table_exists(pre_conn, "appointments") or not await table_exists(post_conn, "appointments"):
        return results

    has_col_pre = await column_exists(pre_conn, "appointments", "previous_slot_date")
    has_col_post = await column_exists(post_conn, "appointments", "previous_slot_date")

    if not has_col_pre or not has_col_post:
        results.append(VerificationResult(
            "previous_slot_date", "appointments", None, False,
            "Column missing in one state"
        ))
        return results

    try:
        rows = await pre_conn.fetch("SELECT id, previous_slot_date FROM appointments")
        for row in rows:
            aid = row["id"]
            pre_val = row["previous_slot_date"]
            post_val = await post_conn.fetchval(
                "SELECT previous_slot_date FROM appointments WHERE id = $1", row["id"]
            )
            passed = pre_val == post_val
            details = f"Pre: {pre_val}, Post: {post_val}"
            results.append(VerificationResult(
                "previous_slot_date", "appointments", str(aid), passed, details
            ))
    except Exception as e:
        results.append(VerificationResult(
            "previous_slot_date", "appointments", None, False, f"Error: {e}"
        ))
    return results

async def verify_doctor_timezones(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify doctor timezone_name values preserved verbatim."""
    results = []
    if not await table_exists(pre_conn, "doctor_profiles") or not await table_exists(post_conn, "doctor_profiles"):
        return results

    has_col_pre = await column_exists(pre_conn, "doctor_profiles", "timezone_name")
    has_col_post = await column_exists(post_conn, "doctor_profiles", "timezone_name")

    if not has_col_pre or not has_col_post:
        results.append(VerificationResult(
            "doctor_timezone", "doctor_profiles", None, False,
            "Column missing in one state"
        ))
        return results

    try:
        pre_tz = {r["id"]: r["timezone_name"] for r in await pre_conn.fetch(
            "SELECT id, timezone_name FROM doctor_profiles"
        )}
        post_tz = {r["id"]: r["timezone_name"] for r in await post_conn.fetch(
            "SELECT id, timezone_name FROM doctor_profiles"
        )}

        for did, pre_val in pre_tz.items():
            post_val = post_tz.get(did)
            passed = post_val == pre_val
            details = f"Pre: {pre_val}, Post: {post_val}"
            results.append(VerificationResult(
                "doctor_timezone", "doctor_profiles", str(did), passed, details
            ))
    except Exception as e:
        results.append(VerificationResult(
            "doctor_timezone", "doctor_profiles", None, False, f"Error: {e}"
        ))
    return results

async def verify_credential_verification(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify credential verification records preserved correctly."""
    results = []
    if not await table_exists(pre_conn, "doctor_profiles") or not await table_exists(post_conn, "doctor_profiles"):
        return results

    required_cols = ["credentials_verified", "credentials_verified_at", "credentials_verified_by"]
    for col in required_cols:
        if not await column_exists(pre_conn, "doctor_profiles", col) or not await column_exists(post_conn, "doctor_profiles", col):
            results.append(VerificationResult(
                "cred_verified", "doctor_profiles", None, False,
                f"Column {col} missing in one state"
            ))
            return results

    try:
        pre_cred = {r["id"]: (r["credentials_verified"], r["credentials_verified_at"], r["credentials_verified_by"])
                   for r in await pre_conn.fetch("""
                       SELECT id, credentials_verified, credentials_verified_at, credentials_verified_by
                       FROM doctor_profiles
                   """)}
        post_cred = {r["id"]: (r["credentials_verified"], r["credentials_verified_at"], r["credentials_verified_by"])
                    for r in await post_conn.fetch("""
                        SELECT id, credentials_verified, credentials_verified_at, credentials_verified_by
                        FROM doctor_profiles
                    """)}

        for did, (pre_v, pre_at, pre_by) in pre_cred.items():
            post_v, post_at, post_by = post_cred.get(did, (None, None, None))
            passed = (pre_v, pre_at, pre_by) == (post_v, post_at, post_by)
            details = f"Pre: v={pre_v} at={pre_at} by={pre_by}, Post: v={post_v} at={post_at} by={post_by}"
            results.append(VerificationResult(
                "cred_verified", "doctor_profiles", str(did), passed, details
            ))
    except Exception as e:
        results.append(VerificationResult(
            "cred_verified", "doctor_profiles", None, False, f"Error: {e}"
        ))
    return results

async def verify_application_documents(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify application and document records."""
    results = []

    if await table_exists(pre_conn, "doctor_application_documents") and await table_exists(post_conn, "doctor_application_documents"):
        try:
            pre_docs = {r["id"] for r in await pre_conn.fetch("SELECT id FROM doctor_application_documents")}
            post_docs = {r["id"] for r in await post_conn.fetch("SELECT id FROM doctor_application_documents")}

            missing = pre_docs - post_docs
            extra = post_docs - pre_docs
            passed = len(missing) == 0 and len(extra) == 0
            details = f"Pre: {len(pre_docs)}, Post: {len(post_docs)}"
            if missing:
                details += f", Missing: {missing}"
            if extra:
                details += f", Extra: {extra}"

            results.append(VerificationResult(
                "doc_ids", "doctor_application_documents", None, passed, details
            ))
        except Exception as e:
            results.append(VerificationResult(
                "doc_ids", "doctor_application_documents", None, False, f"Error: {e}"
            ))

    return results

async def verify_fk_integrity(pre_conn, post_conn) -> List[VerificationResult]:
    """Verify foreign key integrity in post state."""
    results = []

    fks = [
        ('doctor_profiles', 'user_id', 'users'),
        ('patient_profiles', 'user_id', 'users'),
        ('appointments', 'doctor_id', 'doctor_profiles'),
        ('appointments', 'patient_id', 'patient_profiles'),
        ('doctor_applications', 'user_id', 'users'),
        ('doctor_application_documents', 'application_id', 'doctor_applications'),
    ]

    for fk_table, fk_col, ref_table in fks:
        if not await table_exists(post_conn, fk_table) or not await table_exists(post_conn, ref_table):
            results.append(VerificationResult(
                "fk_integrity", f"{fk_table}.{fk_col}", None, False,
                f"Table missing: {fk_table} or {ref_table}"
            ))
            continue

        try:
            orphaned = await post_conn.fetchval(f"""
                SELECT count(*) FROM {fk_table} f
                LEFT JOIN {ref_table} r ON f.{fk_col} = r.id
                WHERE f.{fk_col} IS NOT NULL AND r.id IS NULL
            """)
            passed = orphaned == 0
            details = f"Orphaned FKs: {orphaned}"
            results.append(VerificationResult(
                "fk_integrity", f"{fk_table}.{fk_col}", None, passed, details
            ))
        except Exception as e:
            results.append(VerificationResult(
                "fk_integrity", f"{fk_table}.{fk_col}", None, False, f"Error: {e}"
            ))
    return results

async def run_verification(pre_db: str, post_db: str) -> List[VerificationResult]:
    """Run complete verification between two database states."""
    pre_conn = await asyncpg.connect(**DB_CONFIG, database=pre_db)
    post_conn = await asyncpg.connect(**DB_CONFIG, database=post_db)

    all_results = []

    try:
        # Get common tables
        pre_tables = {r["table_name"] for r in await pre_conn.fetch("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name != 'alembic_version'
        """)}
        post_tables = {r["table_name"] for r in await post_conn.fetch("""
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name != 'alembic_version'
        """)}
        common_tables = sorted(pre_tables & post_tables)

        print(f"Common tables: {common_tables}")

        # Run all verification categories
        all_results.extend(await verify_pk_preservation(pre_conn, post_conn, common_tables))
        all_results.extend(await verify_row_counts(pre_conn, post_conn, common_tables))
        all_results.extend(await verify_role_mapping(pre_conn, post_conn))
        all_results.extend(await verify_appt_instants(pre_conn, post_conn))
        all_results.extend(await verify_appt_calendar_dates(pre_conn, post_conn))
        all_results.extend(await verify_previous_slot_date(pre_conn, post_conn))
        all_results.extend(await verify_doctor_timezones(pre_conn, post_conn))
        all_results.extend(await verify_credential_verification(pre_conn, post_conn))
        all_results.extend(await verify_application_documents(pre_conn, post_conn))
        all_results.extend(await verify_fk_integrity(pre_conn, post_conn))

    finally:
        await pre_conn.close()
        await post_conn.close()

    return all_results

async def main():
    print("=== STATE-AWARE PRESERVATION VERIFICATION ===\n")

    # Test fresh_008 vs legacy_l1 (the main reconciliation path)
    print("=== medislot_migration_test (fresh_008) vs medislot_legacy_l1 ===")
    results = await run_verification("medislot_migration_test", "medislot_legacy_l1")

    # Summarize
    by_category = {}
    for r in results:
        if r.category not in by_category:
            by_category[r.category] = {"pass": 0, "fail": 0, "details": []}
        if r.passed:
            by_category[r.category]["pass"] += 1
        else:
            by_category[r.category]["fail"] += 1
        by_category[r.category]["details"].append(r)

    print("\n=== VERIFICATION SUMMARY ===")
    for cat, data in by_category.items():
        total = data["pass"] + data["fail"]
        status = "PASS" if data["fail"] == 0 else "FAIL"
        print(f"  {cat}: {data['pass']}/{total} {status}")

    print("\n=== FAILED CHECKS ===")
    for cat, data in by_category.items():
        for r in data["details"]:
            if not r.passed:
                pk_info = f" (pk={r.pk})" if r.pk else ""
                print(f"  [{cat}] {r.table}{pk_info}: {r.details}")

if __name__ == "__main__":
    asyncio.run(main())