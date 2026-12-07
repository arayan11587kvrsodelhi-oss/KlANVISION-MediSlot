#!/usr/bin/env python3
"""Schema comparison tool for MediSlot migration equivalence testing."""

import os
import sys
import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Set, Any, Optional
import asyncpg

# Add backend to path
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

@dataclass
class ColumnInfo:
    name: str
    type: str
    nullable: bool
    default: Optional[str]
    is_pk: bool = False

@dataclass
class IndexInfo:
    name: str
    columns: List[str]
    unique: bool
    where: Optional[str] = None

@dataclass
class ConstraintInfo:
    name: str
    type: str  # 'CHECK', 'UNIQUE', 'PRIMARY KEY', 'FOREIGN KEY', 'EXCLUDE'
    definition: str
    columns: List[str] = field(default_factory=list)
    ref_table: Optional[str] = None
    ref_columns: List[str] = field(default_factory=list)
    on_delete: Optional[str] = None

@dataclass
class TableSchema:
    name: str
    columns: Dict[str, ColumnInfo] = field(default_factory=dict)
    indexes: Dict[str, IndexInfo] = field(default_factory=dict)
    constraints: Dict[str, ConstraintInfo] = field(default_factory=dict)

@dataclass
class DatabaseSchema:
    name: str
    tables: Dict[str, TableSchema] = field(default_factory=dict)
    alembic_version: Optional[str] = None
    extensions: List[str] = field(default_factory=list)
    enum_types: Dict[str, List[str]] = field(default_factory=dict)

async def inspect_database(db_name: str) -> DatabaseSchema:
    """Inspect a database and return its complete schema."""
    conn = await asyncpg.connect(
        host=DB_CONFIG["host"],
        port=DB_CONFIG["port"],
        user=DB_CONFIG["user"],
        password=DB_CONFIG["password"],
        database=db_name,
    )

    schema = DatabaseSchema(name=db_name)

    try:
        # Get alembic version
        try:
            result = await conn.fetchrow("SELECT version_num FROM alembic_version")
            if result:
                schema.alembic_version = result["version_num"]
        except:
            pass

        # Get extensions
        ext_rows = await conn.fetch("SELECT extname FROM pg_extension")
        schema.extensions = [r["extname"] for r in ext_rows]

        # Get enum types
        enum_rows = await conn.fetch("""
            SELECT t.typname, e.enumlabel
            FROM pg_type t
            JOIN pg_enum e ON e.enumtypid = t.oid
            WHERE t.typcategory = 'E'
            ORDER BY t.typname, e.enumsortorder
        """)
        for row in enum_rows:
            if row["typname"] not in schema.enum_types:
                schema.enum_types[row["typname"]] = []
            schema.enum_types[row["typname"]].append(row["enumlabel"])

        # Get all tables
        table_rows = await conn.fetch("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            ORDER BY table_name
        """)

        for table_row in table_rows:
            table_name = table_row["table_name"]
            table = TableSchema(name=table_name)

            # Get columns
            col_rows = await conn.fetch("""
                SELECT
                    column_name,
                    data_type,
                    character_maximum_length,
                    is_nullable,
                    column_default,
                    udt_name
                FROM information_schema.columns
                WHERE table_schema = 'public' AND table_name = $1
                ORDER BY ordinal_position
            """, table_name)

            for col in col_rows:
                col_type = col["data_type"]
                if col["character_maximum_length"]:
                    col_type += f"({col['character_maximum_length']})"

                table.columns[col["column_name"]] = ColumnInfo(
                    name=col["column_name"],
                    type=col_type,
                    nullable=col["is_nullable"] == "YES",
                    default=col["column_default"],
                )

            # Get primary keys
            pk_rows = await conn.fetch("""
                SELECT kcu.column_name, tc.constraint_name
                FROM information_schema.table_constraints tc
                JOIN information_schema.key_column_usage kcu
                    ON tc.constraint_name = kcu.constraint_name
                WHERE tc.table_schema = 'public'
                    AND tc.table_name = $1
                    AND tc.constraint_type = 'PRIMARY KEY'
            """, table_name)

            for pk in pk_rows:
                if pk["column_name"] in table.columns:
                    table.columns[pk["column_name"]].is_pk = True

            # Get indexes
            idx_rows = await conn.fetch("""
                SELECT
                    indexname,
                    indexdef
                FROM pg_indexes
                WHERE schemaname = 'public' AND tablename = $1
            """, table_name)

            for idx in idx_rows:
                idx_def = idx["indexdef"]
                # Parse index columns and where clause
                import re
                cols_match = re.search(r'\((.*?)\)', idx_def)
                where_match = re.search(r'WHERE (.+)$', idx_def)
                unique = 'UNIQUE' in idx_def.upper()

                table.indexes[idx["indexname"]] = IndexInfo(
                    name=idx["indexname"],
                    columns=[c.strip() for c in cols_match.group(1).split(',')] if cols_match else [],
                    unique=unique,
                    where=where_match.group(1) if where_match else None,
                )

            # Get constraints
            const_rows = await conn.fetch("""
                SELECT
                    tc.constraint_name,
                    tc.constraint_type,
                    kcu.column_name,
                    ccu.table_name AS ref_table,
                    ccu.column_name AS ref_column,
                    rc.delete_rule
                FROM information_schema.table_constraints tc
                LEFT JOIN information_schema.key_column_usage kcu
                    ON tc.constraint_name = kcu.constraint_name
                    AND tc.table_schema = kcu.table_schema
                LEFT JOIN information_schema.constraint_column_usage ccu
                    ON tc.constraint_name = ccu.constraint_name
                    AND tc.table_schema = ccu.table_schema
                LEFT JOIN information_schema.referential_constraints rc
                    ON tc.constraint_name = rc.constraint_name
                    AND tc.table_schema = rc.constraint_schema
                WHERE tc.table_schema = 'public' AND tc.table_name = $1
                ORDER BY tc.constraint_name, kcu.ordinal_position
            """, table_name)

            # Group constraints by name
            constraints_by_name = {}
            for c in const_rows:
                name = c["constraint_name"]
                if name not in constraints_by_name:
                    constraints_by_name[name] = {
                        "type": c["constraint_type"],
                        "columns": [],
                        "ref_table": c["ref_table"],
                        "ref_columns": [],
                        "on_delete": c["delete_rule"],
                    }
                if c["column_name"]:
                    constraints_by_name[name]["columns"].append(c["column_name"])
                if c["ref_column"]:
                    constraints_by_name[name]["ref_columns"].append(c["ref_column"])

            # Get CHECK and EXCLUDE constraint definitions
            check_rows = await conn.fetch("""
                SELECT conname, pg_get_constraintdef(oid) as def, contype
                FROM pg_constraint
                WHERE conrelid = $1::regclass
                ORDER BY conname
            """, table_name)

            for ck in check_rows:
                ctype = ck["contype"]
                if ctype == 'c':
                    ctype = 'CHECK'
                elif ctype == 'x':
                    ctype = 'EXCLUDE'
                elif ctype == 'u':
                    ctype = 'UNIQUE'
                elif ctype == 'p':
                    ctype = 'PRIMARY KEY'
                elif ctype == 'f':
                    ctype = 'FOREIGN KEY'

                if ck["conname"] in constraints_by_name:
                    constraints_by_name[ck["conname"]]["definition"] = ck["def"]
                else:
                    constraints_by_name[ck["conname"]] = {
                        "type": ctype,
                        "definition": ck["def"],
                        "columns": [],
                        "ref_table": None,
                        "ref_columns": [],
                        "on_delete": None,
                    }

            for name, info in constraints_by_name.items():
                table.constraints[name] = ConstraintInfo(
                    name=name,
                    type=info["type"],
                    definition=info.get("definition", ""),
                    columns=info["columns"],
                    ref_table=info["ref_table"],
                    ref_columns=info["ref_columns"],
                    on_delete=info["on_delete"],
                )

            schema.tables[table_name] = table

    finally:
        await conn.close()

    return schema

def compare_schemas(db1: DatabaseSchema, db2: DatabaseSchema) -> List[str]:
    """Compare two database schemas and return list of differences."""
    diffs = []

    # Compare alembic version
    if db1.alembic_version != db2.alembic_version:
        diffs.append(f"Alembic version: {db1.name}={db1.alembic_version} vs {db2.name}={db2.alembic_version}")

    # Compare extensions
    ext1 = set(db1.extensions)
    ext2 = set(db2.extensions)
    if ext1 != ext2:
        diffs.append(f"Extensions: {db1.name}={ext1} vs {db2.name}={ext2}")

    # Compare enum types
    for enum_name in set(db1.enum_types.keys()) | set(db2.enum_types.keys()):
        labels1 = db1.enum_types.get(enum_name, [])
        labels2 = db2.enum_types.get(enum_name, [])
        if labels1 != labels2:
            diffs.append(f"Enum {enum_name}: {db1.name}={labels1} vs {db2.name}={labels2}")

    # Compare tables
    all_tables = set(db1.tables.keys()) | set(db2.tables.keys())
    for table_name in sorted(all_tables):
        t1 = db1.tables.get(table_name)
        t2 = db2.tables.get(table_name)

        if t1 is None:
            diffs.append(f"Table {table_name}: MISSING in {db1.name}, present in {db2.name}")
            continue
        if t2 is None:
            diffs.append(f"Table {table_name}: present in {db1.name}, MISSING in {db2.name}")
            continue

        # Compare columns
        all_cols = set(t1.columns.keys()) | set(t2.columns.keys())
        for col_name in sorted(all_cols):
            c1 = t1.columns.get(col_name)
            c2 = t2.columns.get(col_name)

            if c1 is None:
                diffs.append(f"  {table_name}.{col_name}: MISSING in {db1.name}")
                continue
            if c2 is None:
                diffs.append(f"  {table_name}.{col_name}: MISSING in {db2.name}")
                continue

            if c1.type != c2.type:
                diffs.append(f"  {table_name}.{col_name} type: {db1.name}={c1.type} vs {db2.name}={c2.type}")
            if c1.nullable != c2.nullable:
                diffs.append(f"  {table_name}.{col_name} nullable: {db1.name}={c1.nullable} vs {db2.name}={c2.nullable}")
            if c1.default != c2.default:
                diffs.append(f"  {table_name}.{col_name} default: {db1.name}={c1.default} vs {db2.name}={c2.default}")
            if c1.is_pk != c2.is_pk:
                diffs.append(f"  {table_name}.{col_name} pk: {db1.name}={c1.is_pk} vs {db2.name}={c2.is_pk}")

        # Compare indexes
        all_idx = set(t1.indexes.keys()) | set(t2.indexes.keys())
        for idx_name in sorted(all_idx):
            i1 = t1.indexes.get(idx_name)
            i2 = t2.indexes.get(idx_name)

            if i1 is None:
                diffs.append(f"  Index {idx_name}: MISSING in {db1.name}")
                continue
            if i2 is None:
                diffs.append(f"  Index {idx_name}: MISSING in {db2.name}")
                continue

            if i1.columns != i2.columns:
                diffs.append(f"  Index {idx_name} columns: {db1.name}={i1.columns} vs {db2.name}={i2.columns}")
            if i1.unique != i2.unique:
                diffs.append(f"  Index {idx_name} unique: {db1.name}={i1.unique} vs {db2.name}={i2.unique}")
            if i1.where != i2.where:
                diffs.append(f"  Index {idx_name} where: {db1.name}={i1.where} vs {db2.name}={i2.where}")

        # Compare constraints
        all_const = set(t1.constraints.keys()) | set(t2.constraints.keys())
        for const_name in sorted(all_const):
            c1 = t1.constraints.get(const_name)
            c2 = t2.constraints.get(const_name)

            if c1 is None:
                diffs.append(f"  Constraint {const_name}: MISSING in {db1.name}")
                continue
            if c2 is None:
                diffs.append(f"  Constraint {const_name}: MISSING in {db2.name}")
                continue

            if c1.type != c2.type:
                diffs.append(f"  Constraint {const_name} type: {db1.name}={c1.type} vs {db2.name}={c2.type}")
            if c1.definition != c2.definition:
                diffs.append(f"  Constraint {const_name} def: {db1.name}={c1.definition} vs {db2.name}={c2.definition}")
            if c1.columns != c2.columns:
                diffs.append(f"  Constraint {const_name} cols: {db1.name}={c1.columns} vs {db2.name}={c2.columns}")
            if c1.ref_table != c2.ref_table:
                diffs.append(f"  Constraint {const_name} ref_table: {db1.name}={c1.ref_table} vs {db2.name}={c2.ref_table}")
            if c1.ref_columns != c2.ref_columns:
                diffs.append(f"  Constraint {const_name} ref_cols: {db1.name}={c1.ref_columns} vs {db2.name}={c2.ref_columns}")
            if c1.on_delete != c2.on_delete:
                diffs.append(f"  Constraint {const_name} on_delete: {db1.name}={c1.on_delete} vs {db2.name}={c2.on_delete}")

    return diffs

async def main():
    print("Inspecting databases...")
    schemas = {}
    for key, db_name in DATABASES.items():
        print(f"  Inspecting {db_name}...")
        schemas[key] = await inspect_database(db_name)

    print("\n=== SCHEMA COMPARISONS ===\n")

    # Fresh vs Legacy L1 (should be equivalent after reconciliation)
    print(f"--- {DATABASES['fresh_008']} vs {DATABASES['legacy_l1']} ---")
    diffs = compare_schemas(schemas["fresh_008"], schemas["legacy_l1"])
    if diffs:
        for d in diffs:
            print(f"  DIFF: {d}")
    else:
        print("  IDENTICAL")

    print(f"\n--- {DATABASES['fresh_008']} vs {DATABASES['legacy_l2']} ---")
    diffs = compare_schemas(schemas["fresh_008"], schemas["legacy_l2"])
    if diffs:
        for d in diffs:
            print(f"  DIFF: {d}")
    else:
        print("  IDENTICAL")

    print(f"\n--- {DATABASES['fresh_008']} vs {DATABASES['partial_01']} ---")
    diffs = compare_schemas(schemas["fresh_008"], schemas["partial_01"])
    if diffs:
        for d in diffs:
            print(f"  DIFF: {d}")
    else:
        print("  IDENTICAL")

    # Detailed output for key tables
    print("\n=== DETAILED TABLE COMPARISON (appointments) ===")
    for key, schema in schemas.items():
        if "appointments" in schema.tables:
            t = schema.tables["appointments"]
            print(f"\n{key} ({DATABASES[key]}):")
            for col_name, col in t.columns.items():
                print(f"  {col_name}: {col.type}, nullable={col.nullable}, default={col.default}, pk={col.is_pk}")
            for const_name, const in t.constraints.items():
                print(f"  CONSTRAINT {const_name}: {const.type} - {const.definition}")
            for idx_name, idx in t.indexes.items():
                print(f"  INDEX {idx_name}: {idx.columns}, unique={idx.unique}, where={idx.where}")

if __name__ == "__main__":
    asyncio.run(main())