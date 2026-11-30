import { spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export type LocalAppointmentRow = {
  id: string;
  status: string;
  time: string;
  day: string;
  patient_id: string;
};

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO_ROOT = path.resolve(HERE, '..', '..', '..');
const PYTHON = path.join(REPO_ROOT, 'backend', 'venv', 'Scripts', 'python.exe');
const SCRIPT = path.join(REPO_ROOT, 'tests', 'e2e', 'support', 'local_db_assert.py');

/**
 * Read-only PostgreSQL check for the E2E "occupied slot" test.
 *
 * Targets ONLY the local disposable cluster (the Python helper hardcodes
 * localhost:5433/medislot_integration_test and re-verifies the server address
 * before answering). The password comes from PGTEST_PASS, which this process
 * exports from the repo-root .env file if it is not already set.
 */
export function countAppointmentsForSlot(input: {
  doctorId: string;
  iso: string;
  time24h: string;
}): number {
  const env = { ...process.env };
  if (!env.PGTEST_PASS) {
    throw new Error('PGTEST_PASS is required for the local disposable database check');
  }

  const result = spawnSync(PYTHON, [SCRIPT], {
    input: JSON.stringify(input),
    encoding: 'utf8',
    env,
    timeout: 30_000,
  });

  if (result.error) throw result.error;
  if (result.status !== 0) {
    throw new Error(`local DB assertion failed (exit ${result.status}): ${result.stderr || result.stdout}`);
  }

  const parsed = JSON.parse(result.stdout.trim()) as { count: number; rows: LocalAppointmentRow[] };
  return parsed.count;
}
