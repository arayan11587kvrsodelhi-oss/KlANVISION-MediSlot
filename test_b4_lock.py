import asyncpg
import asyncio
import time

# hashtext('medislot_legacy_reconcile') = 5561473289912930932
LOCK_KEY = 5561473289912930932

async def test():
    print(f'=== Advisory Lock Tests with key = {LOCK_KEY} ===')
    print(f'Key type: {type(LOCK_KEY)}, fits in signed 64-bit: {LOCK_KEY <= 9223372036854775807}')

    # Test 1: Two connections competing for same lock
    print('\n=== Test 1: Two connections competing for pg_advisory_xact_lock ===')
    conn1 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')
    conn2 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    # Connection 1 acquires lock in transaction
    await conn1.execute('BEGIN')
    await conn1.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
    print('Conn1: Acquired lock in transaction')

    # Connection 2 tries to acquire same lock (should block)
    print('Conn2: Attempting to acquire same lock...')
    start = time.time()
    try:
        await asyncio.wait_for(conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY), timeout=3.0)
        print('Conn2: Acquired lock (unexpected!)')
    except asyncio.TimeoutError:
        elapsed = time.time() - start
        print(f'Conn2: BLOCKED as expected after {elapsed:.1f}s')

    # Connection 1 commits (releases lock)
    await conn1.execute('COMMIT')
    print('Conn1: Committed (lock released)')

    # Connection 2 should now acquire
    try:
        await asyncio.wait_for(conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY), timeout=3.0)
        print('Conn2: Acquired lock after Conn1 released')
    except asyncio.TimeoutError:
        print('Conn2: Still blocked (unexpected!)')

    await conn1.close()
    await conn2.close()

    # Test 2: Lock timeout
    print('\n=== Test 2: Lock timeout with SET LOCAL lock_timeout ===')
    conn1 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')
    conn2 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    await conn1.execute('BEGIN')
    await conn1.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
    print('Conn1: Acquired lock')

    await conn2.execute('BEGIN')
    await conn2.execute("SET LOCAL lock_timeout = '1s'")
    print('Conn2: Set lock_timeout = 1s')

    start = time.time()
    try:
        await conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
        print('Conn2: Acquired lock (unexpected)')
    except Exception as e:
        elapsed = time.time() - start
        print(f'Conn2: ERROR after {elapsed:.1f}s: {type(e).__name__}: {e}')

    await conn1.execute('COMMIT')
    await conn1.close()
    await conn2.close()

    # Test 3: Release after rollback
    print('\n=== Test 3: Lock released after ROLLBACK ===')
    conn1 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')
    conn2 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    await conn1.execute('BEGIN')
    await conn1.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
    print('Conn1: Acquired lock in transaction')

    # Conn1 rolls back
    await conn1.execute('ROLLBACK')
    print('Conn1: Rolled back (lock should be released)')

    # Conn2 should acquire immediately
    start = time.time()
    await conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
    elapsed = time.time() - start
    print(f'Conn2: Acquired lock after {elapsed:.3f}s (immediate = rollback released lock)')

    await conn1.close()
    await conn2.close()

    # Test 4: pg_advisory_lock (session-scoped) vs pg_advisory_xact_lock
    print('\n=== Test 4: pg_advisory_lock (session) vs pg_advisory_xact_lock (transaction) ===')
    conn1 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')
    conn2 = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    # Conn1 acquires session lock
    await conn1.execute('SELECT pg_advisory_lock($1)', LOCK_KEY)
    print('Conn1: Acquired SESSION lock')

    # Conn2 tries transaction lock (should block because session lock held)
    start = time.time()
    try:
        await asyncio.wait_for(conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY), timeout=2.0)
        print('Conn2: Acquired transaction lock (unexpected)')
    except asyncio.TimeoutError:
        elapsed = time.time() - start
        print(f'Conn2: BLOCKED by session lock after {elapsed:.1f}s')

    # Conn1 releases session lock
    await conn1.execute('SELECT pg_advisory_unlock($1)', LOCK_KEY)
    print('Conn1: Released session lock')

    # Conn2 should now acquire
    try:
        await asyncio.wait_for(conn2.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY), timeout=2.0)
        print('Conn2: Acquired transaction lock after session lock released')
    except asyncio.TimeoutError:
        print('Conn2: Still blocked')

    await conn1.close()
    await conn2.close()

    # Test 5: Same transaction boundary - lock and operations
    print('\n=== Test 5: Lock and operations in same transaction ===')
    conn = await asyncpg.connect('postgresql://postgres@127.0.0.1:5434/medislot_integration_test')

    await conn.execute('BEGIN')
    await conn.execute('SELECT pg_advisory_xact_lock($1)', LOCK_KEY)
    print('Acquired lock in transaction')

    # Simulate fingerprinting
    tables = await conn.fetch('SELECT table_name FROM information_schema.tables WHERE table_schema = $1', 'public')
    print(f'Tables found: {len(tables)}')

    # Simulate reconciliation operations
    await conn.execute('CREATE TABLE IF NOT EXISTS test_reconcile (id SERIAL PRIMARY KEY, data TEXT)')
    print('Created test table')

    # Commit - lock released
    await conn.execute('COMMIT')
    print('Committed - lock released')

    # Verify table exists
    tables = await conn.fetch('SELECT table_name FROM information_schema.tables WHERE table_schema = $1', 'public')
    print(f'Tables after commit: {len(tables)}')

    await conn.close()

asyncio.run(test())