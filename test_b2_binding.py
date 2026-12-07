import asyncpg
import asyncio
from datetime import date, datetime, timezone

async def test():
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    # Create test table
    await conn.execute('''
        CREATE TABLE test_binding (
            id SERIAL PRIMARY KEY,
            dt_tz TIMESTAMPTZ,
            dt_naive TIMESTAMP WITHOUT TIME ZONE
        )
    ''')

    print('=== Test 1: Python date -> TIMESTAMPTZ (default UTC session) ===')
    test_date = date(2026, 3, 8)
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES ($1)', test_date)
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE id = 1')
    print(f'Input: Python date = {test_date}')
    print(f'Stored TIMESTAMPTZ: {row[0]}')
    print(f'Cast to DATE: {row[1]}')
    print(f'Type of stored value: {type(row[0])}')
    print()

    # Test 2: Python naive datetime -> TIMESTAMPTZ
    print('=== Test 2: Python naive datetime -> TIMESTAMPTZ ===')
    test_naive = datetime(2026, 3, 8, 0, 0, 0)
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES ($1)', test_naive)
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE id = 2')
    print(f'Input: Python naive datetime = {test_naive}')
    print(f'Stored TIMESTAMPTZ: {row[0]}')
    print(f'Cast to DATE: {row[1]}')
    print()

    # Test 3: Python aware datetime (UTC) -> TIMESTAMPTZ
    print('=== Test 3: Python aware datetime (UTC) -> TIMESTAMPTZ ===')
    test_aware = datetime(2026, 3, 8, 14, 30, 0, tzinfo=timezone.utc)
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES ($1)', test_aware)
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE id = 3')
    print(f'Input: Python aware datetime (UTC) = {test_aware}')
    print(f'Stored TIMESTAMPTZ: {row[0]}')
    print(f'Cast to DATE: {row[1]}')
    print()

    # Test 4: With non-UTC session timezone
    print('=== Test 4: Python date -> TIMESTAMPTZ (session timezone America/Los_Angeles) ===')
    await conn.execute('SET TIME ZONE "America/Los_Angeles"')
    test_date2 = date(2026, 3, 8)
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES ($1)', test_date2)
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE id = 4')
    print(f'Input: Python date = {test_date2}')
    print(f'Session TZ: America/Los_Angeles')
    print(f'Stored TIMESTAMPTZ: {row[0]}')
    print(f'Cast to DATE: {row[1]}')
    print()

    # Test 5: With non-UTC session timezone, naive datetime
    print('=== Test 5: Python naive datetime -> TIMESTAMPTZ (session timezone America/Los_Angeles) ===')
    test_naive2 = datetime(2026, 3, 8, 0, 0, 0)
    await conn.execute('INSERT INTO test_binding (dt_tz) VALUES ($1)', test_naive2)
    row = await conn.fetchrow('SELECT dt_tz, dt_tz::date FROM test_binding WHERE id = 5')
    print(f'Input: Python naive datetime = {test_naive2}')
    print(f'Session TZ: America/Los_Angeles')
    print(f'Stored TIMESTAMPTZ: {row[0]}')
    print(f'Cast to DATE: {row[1]}')
    print()

    # Test 6: Check what TIMESTAMP WITHOUT TIME ZONE stores
    print('=== Test 6: Python date -> TIMESTAMP WITHOUT TIME ZONE ===')
    await conn.execute('SET TIME ZONE "UTC"')
    test_date3 = date(2026, 3, 8)
    await conn.execute('INSERT INTO test_binding (dt_naive) VALUES ($1)', test_date3)
    row = await conn.fetchrow('SELECT dt_naive FROM test_binding WHERE id = 6')
    print(f'Input: Python date = {test_date3}')
    print(f'Stored naive TIMESTAMP: {row[0]}')
    print(f'Type: {type(row[0])}')
    print()

    # Test 7: Check what asyncpg returns when reading TIMESTAMPTZ
    print('=== Test 7: Reading TIMESTAMPTZ back to Python ===')
    row = await conn.fetchrow('SELECT dt_tz FROM test_binding WHERE id = 1')
    print(f'Row 1 (UTC session, date input): {row[0]}, type: {type(row[0])}')
    row = await conn.fetchrow('SELECT dt_tz FROM test_binding WHERE id = 4')
    print(f'Row 4 (PST session, date input): {row[0]}, type: {type(row[0])}')

    await conn.close()

asyncio.run(test())