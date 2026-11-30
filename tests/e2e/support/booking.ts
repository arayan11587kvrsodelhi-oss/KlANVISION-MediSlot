/**
 * Shared helpers for MediSlot E2E booking tests.
 *
 * Everything here mirrors the REAL rendered UI (verified against
 * src/pages/patient/BookAppointmentPage.tsx, src/components/ui/DatePicker.tsx,
 * src/components/booking/SlotGrid.tsx, src/components/ui/AppointmentCard.tsx and
 * src/pages/patient/PatientAppointmentsPage.tsx). No mocks, no route interception:
 * every step below is a real browser action against the real Vite proxy and the
 * real FastAPI backend backed by the local disposable PostgreSQL database.
 */

import type { Page, Response } from '@playwright/test';

export type ServiceErrors = {
  console: string[];
  pageErrors: string[];
  failedRequests: string[];
  serverErrors: string[];
};

/** Attach console / pageerror / network listeners and return the live buckets. */
export function trackBrowserErrors(page: Page): ServiceErrors {
  const errors: ServiceErrors = {
    console: [],
    pageErrors: [],
    failedRequests: [],
    serverErrors: [],
  };

  page.on('console', (msg) => {
    if (msg.type() !== 'error') return;
    const text = msg.text();
    // A signed-out visitor hitting /auth/me is an expected 401, already covered
    // by the UI's own signed-out handling. React's devtools hint is not an error.
    if (/status of 401 \(Unauthorized\)/.test(text)) return;
    // Expected, deliberately-exercised HTTP outcomes are handled by the tests
    // themselves (e.g. the 409 when a second patient contests an occupied slot);
    // the browser logs every 4xx fetch as a console error.
    if (/\(Request Error\)|Failed to load resource: the server responded with a status of 4\d\d/.test(text)) return;
    errors.console.push(text);
  });
  page.on('pageerror', (err) => errors.pageErrors.push(err.message));
  page.on('requestfailed', (req) => {
    const failure = req.failure()?.errorText ?? 'unknown';
    // Navigation cancelled because the SPA moved on is not a defect.
    if (/ERR_ABORTED/.test(failure)) return;
    errors.failedRequests.push(`${req.method()} ${req.url()} :: ${failure}`);
  });
  page.on('response', (res: Response) => {
    if (!res.url().includes('/api/')) return;
    if (res.status() >= 500) errors.serverErrors.push(`${res.status()} ${res.request().method()} ${res.url()}`);
  });

  return errors;
}

export function assertNoServiceErrors(errors: ServiceErrors): void {
  const summary = {
    console: errors.console,
    pageErrors: errors.pageErrors,
    failedRequests: errors.failedRequests,
    serverErrors: errors.serverErrors,
  };
  if (summary.console.length || summary.pageErrors.length || summary.failedRequests.length || summary.serverErrors.length) {
    throw new Error(`Browser/network errors detected: ${JSON.stringify(summary, null, 2)}`);
  }
}

/** Regex that matches the app's human-readable slot labels, e.g. "9:00 AM". */
export const SLOT_NAME = /^\d{1,2}:\d{2}\s?(AM|PM)$/;

/** Radiogroup of quick-pick days rendered by <DatePicker>. */
export function dateStrip(page: Page) {
  return page.getByRole('radiogroup', { name: 'Appointment date' });
}

/** Radiogroup of time slots rendered by <SlotGrid>. */
export function slotGrid(page: Page) {
  return page.getByRole('radiogroup', { name: 'Available time slots' });
}
