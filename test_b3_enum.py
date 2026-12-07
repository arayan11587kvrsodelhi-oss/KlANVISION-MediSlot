import asyncpg
import asyncio
from enum import Enum as PyEnum

class UserRole(str, PyEnum):
    PATIENT = "patient"
    DOCTOR = "doctor"
    ADMIN = "admin"

async def test():
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    # Create native enum type
    print('=== Creating native enum type ===')
    await conn.execute("DROP TYPE IF EXISTS userrole")
    await conn.execute("CREATE TYPE userrole AS ENUM ('PATIENT', 'DOCTOR', 'ADMIN')")

    # Create test table
    await conn.execute('''
        CREATE TABLE test_enum (
            id SERIAL PRIMARY KEY,
            role userrole NOT NULL,
            name TEXT
        )
    ''')

    print('\n=== Test 1: Insert via asyncpg with enum label (uppercase) ===')
    await conn.execute('INSERT INTO test_enum (role, name) VALUES ($1, $2)', 'PATIENT', 'Test Patient')
    row = await conn.fetchrow('SELECT role, name FROM test_enum WHERE id = 1')
    print(f'Inserted: PATIENT, Retrieved: {row[0]}, type: {type(row[0])}')
    print(f'Value equality with "PATIENT": {row[0] == "PATIENT"}')
    print(f'Value equality with "patient": {row[0] == "patient"}')

    print('\n=== Test 2: Insert with lowercase (should FAIL) ===')
    try:
        await conn.execute('INSERT INTO test_enum (role, name) VALUES ($1, $2)', 'patient', 'Test Patient Lower')
        print('ERROR: Insert should have failed but succeeded!')
    except Exception as e:
        print(f'Expected failure: {e}')

    print('\n=== Test 3: ORM-style insert (simulating SQLAlchemy values_callable) ===')
    for role_enum in UserRole:
        await conn.execute('INSERT INTO test_enum (role, name) VALUES ($1, $2)', role_enum.name, f'Test {role_enum.value}')
    rows = await conn.fetch('SELECT role, name FROM test_enum ORDER BY id')
    for row in rows:
        print(f'Role: {row[0]}, Name: {row[1]}')

    print('\n=== Test 4: SQLAlchemy-style filter (WHERE role = $1) ===')
    row = await conn.fetchrow('SELECT role, name FROM test_enum WHERE role = $1', 'DOCTOR')
    print(f'Filter with "DOCTOR": {row}')
    row = await conn.fetchrow('SELECT role, name FROM test_enum WHERE role = $1', 'doctor')
    print(f'Filter with "doctor": {row}')

    print('\n=== Test 5: IN query with enum labels ===')
    rows = await conn.fetch('SELECT role, name FROM test_enum WHERE role IN ($1, $2)', 'PATIENT', 'DOCTOR')
    print(f'IN (PATIENT, DOCTOR): {len(rows)} rows')
    for row in rows:
        print(f'  {row[0]}: {row[1]}')

    print('\n=== Test 6: Raw SQL insert with lowercase (fixture style) ===')
    try:
        await conn.execute("INSERT INTO test_enum (role, name) VALUES ('patient', 'Raw SQL Lower')")
        print('ERROR: Raw SQL insert should have failed!')
    except Exception as e:
        print(f'Expected failure: {e}')

    print('\n=== Test 7: Raw SQL insert with uppercase ===')
    await conn.execute("INSERT INTO test_enum (role, name) VALUES ('ADMIN', 'Raw SQL Upper')")
    row = await conn.fetchrow('SELECT role, name FROM test_enum WHERE name = $1', 'Raw SQL Upper')
    print(f'Inserted via raw SQL: {row}')

    print('\n=== Test 8: API serialization simulation (lowercase output) ===')
    rows = await conn.fetch('SELECT role FROM test_enum')
    for row in rows:
        role_val = row[0]
        serialized = str(role_val).lower()
        print(f'DB value: {role_val} -> API serialized: {serialized}')

    print('\n=== Test 9: Enum order and labels ===')
    enum_info = await conn.fetch('''
        SELECT enumlabel, enumsortorder
        FROM pg_enum e
        JOIN pg_type t ON e.enumtypid = t.oid
        WHERE t.typname = 'userrole'
        ORDER BY e.enumsortorder
    ''')
    for row in enum_info:
        print(f'Label: {row[0]}, Order: {row[1]}')

    await conn.close()

asyncio.run(test())