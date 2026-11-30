import { test, expect, type Page } from '@playwright/test';
import {
  assertNoServiceErrors,
  dateStrip,
  SLOT_NAME,
  slotGrid,
  trackBrowserErrors,
} from './support/booking';
import { countAppointmentsForSlot } from './support/local-db';

/**
 * Appointment booking E2E.
 *
 * Selectors are derived from the components that actually render the booking
 * UI:
 *   - BookAppointmentPage  -> heading "Book an appointment", <Select label="Doctor">,
 *                             <DatePicker label="Appointment date">, <Select label="Reason">,
 *                             summary aside, "Confirm booking" button.
 *   - DatePicker           -> radiogroup "Appointment date" of radio buttons whose
 *                             accessible name is e.g. "Monday, November 30, 2026".
 *   - SlotGrid             -> radiogroup "Available time slots"; each offered slot is a
 *                             radio named e.g. "9:00 AM". The backend endpoint
 *                             GET /appointments/doctors/{id}/slots deliberately returns
 *                             only FREE slots, so an occupied slot is absent from the
 *                             grid rather than rendered as disabled.
 *   - PatientAppointmentsPage -> heading "My appointments", tabs Upcoming/Previous/
 *                             Cancelled, <article> cards with <h3> doctor name and
 *                             a "Scheduled" status badge.
 *
 * No API is mocked: the browser talks to the Vite proxy, which forwards to the
 * FastAPI backend on the local disposable PostgreSQL cluster.
 */

const PATIENT_PASSWORD = 'Test1234!';
const FIXTURE_DOCTOR = 'Dr. Aria Booking';

/**
 * Register a unique patient through the real registration form (also signs in).
 *
 * Sign-in is confirmed by the patient navigation chrome ("Sign out"), not only
 * by the URL: the layout re-renders from the shared session store after
 * registration, so waiting for the chrome is a positive end-to-end signal.
 */
async function registerPatient(page: Page, email: string) {
  await page.goto('#/register', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('tab', { name: 'Patient', selected: true })).toBeVisible();

  await page.getByLabel('Full name').fill('Test Patient');
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Phone number').fill('+15550001');
  await page.getByLabel('Date of birth').fill('1990-01-01');
  await page.getByLabel('Gender').selectOption('Other');
  await expect(page.getByText('Age on record:')).toBeVisible();
  await page.getByLabel('Password').fill(PATIENT_PASSWORD);

  const submit = page.getByRole('button', { name: 'Create patient account' });
  await expect(submit).toBeEnabled({ timeout: 10000 });
  await submit.click();

  // The patient navigation chrome only exists for a signed-in patient, so it is a
  // positive signal that registration + session load finished.
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible({ timeout: 30000 });
  await expect(page).toHaveURL(/\/patient/);
}

/** Register a unique second patient on a fresh page load (separate context). */
async function registerSecondPatient(page: Page, email: string) {
  await page.goto('#/register', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('tab', { name: 'Patient', selected: true })).toBeVisible();
  await page.getByLabel('Full name').fill('Second Patient');
  await page.getByLabel('Email address').fill(email);
  await page.getByLabel('Phone number').fill('+15550002');
  await page.getByLabel('Date of birth').fill('1988-05-05');
  await page.getByLabel('Gender').selectOption('Female');
  await expect(page.getByText('Age on record:')).toBeVisible();
  await page.getByLabel('Password').fill(PATIENT_PASSWORD);

  const submit = page.getByRole('button', { name: 'Create patient account' });
  await expect(submit).toBeEnabled({ timeout: 10000 });
  await submit.click();

  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible({ timeout: 30000 });
  await expect(page).toHaveURL(/\/patient/);
}

type SlotProbe = { name: string };

/** Open the booking page and select a doctor; the doctor's week is then browsable. */
async function openDoctor(page: Page, doctorLabel: string) {
  await page.goto('#/book', { waitUntil: 'domcontentloaded' });
  await expect(page.getByRole('heading', { name: 'Book an appointment' })).toBeVisible();

  const doctorSelect = page.getByLabel('Doctor');
  await doctorSelect.selectOption({ label: doctorLabel });
  // The helper line under the select confirms the doctor-specific summary loaded.
  await expect(page.getByText(/minute visits?/)).toBeVisible();
  return doctorSelect;
}

/** Wait for the slot grid / empty state to settle for the selected day. */
async function waitForSlots(page: Page) {
  await Promise.race([
    slotGrid(page).waitFor({ state: 'visible', timeout: 15000 }),
    page.getByText('No availability on this day').waitFor({ state: 'visible', timeout: 15000 }),
  ]);
}

/** Names of the slots that are actually offered (enabled) in the current grid. */
async function offeredSlots(page: Page) {
  const radios = slotGrid(page).getByRole('radio');
  const probes: SlotProbe[] = [];
  const count = await radios.count();
  for (let i = 0; i < count; i++) {
    const radio = radios.nth(i);
    const name = (await radio.getAttribute('aria-label')) ?? '';
    if (!SLOT_NAME.test(name.replace(', unavailable', ''))) continue;
    if (await radio.isEnabled()) probes.push({ name });
  }
  return probes;
}

/** Pick the first offered slot and return its accessible name. */
async function pickFirstOpenSlot(page: Page) {
  const radios = slotGrid(page).getByRole('radio');
  const count = await radios.count();
  for (let i = 0; i < count; i++) {
    const radio = radios.nth(i);
    const name = (await radio.getAttribute('aria-label')) ?? '';
    if (!SLOT_NAME.test(name)) continue; // occupied slots carry ", unavailable"
    if (!(await radio.isEnabled())) continue;
    await radio.click();
    await expect(radio).toHaveAttribute('aria-checked', 'true');
    return name;
  }
  return null;
}

/**
 * Select the soonest quick-pick day (today .. +13) that still offers a free slot.
 *
 * The fixture doctor works every weekday, so tests must not assume a particular
 * weekday is free: earlier runs legitimately consume slots. The returned radio is
 * the one the form now has selected, so callers keep asserting the exact date.
 */
async function selectFirstOpenWeekday(page: Page) {
  const days = dateStrip(page).getByRole('radio');
  const total = await days.count();
  for (let i = 0; i < total; i++) {
    const day = days.nth(i);
    if (!(await day.isEnabled())) continue;
    const label = (await day.getAttribute('aria-label')) ?? '';
    await day.click();
    await expect(day).toHaveAttribute('aria-checked', 'true');
    await waitForSlots(page);
    if ((await offeredSlots(page)).length > 0) return { day, label, index: i };
  }
  throw new Error('No quick-pick day in the next 14 days has an open slot');
}

/** ISO date for the quick-pick radio at position `index` (0 = today). */
function isoForStripIndex(index: number): string {
  const d = new Date();
  d.setDate(d.getDate() + index);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

test.describe('Appointment Booking', () => {
  // Each test registers a real patient (and scenario 3 registers a second one in
  // a separate browser context) through the live dev server + API + PostgreSQL.
  test.setTimeout(120_000);

  test.beforeEach(async ({ page }) => {
    await registerPatient(page, `patient.${Date.now()}.${test.info().workerIndex}@test.example`);
  });

  test('patient can view available doctors and appointment slots', async ({ page }) => {
    const errors = trackBrowserErrors(page);

    await page.goto('#/book', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Book an appointment' })).toBeVisible();

    // Step 1: the doctor list comes from GET /api/v1/doctors (real data). The
    // <select> stays disabled until the directory request finishes.
    const doctorSelect = page.getByLabel('Doctor');
    await expect(doctorSelect).toBeEnabled({ timeout: 15000 });
    const options = doctorSelect.getByRole('option');
    await expect(options.first()).toBeAttached();
    const optionTexts: string[] = [];
    for (let i = 0; i < (await options.count()); i++) optionTexts.push((await options.nth(i).innerText()).trim());
    expect(optionTexts.length).toBeGreaterThan(1); // "Choose a doctor" + at least one doctor
    expect(optionTexts).toContain('Dr. Verified · Cardiology');
    expect(optionTexts).toContain(`${FIXTURE_DOCTOR} · General Practice`);

    // Step 2: picking a doctor shows that doctor's real details and slots.
    await doctorSelect.selectOption({ label: `${FIXTURE_DOCTOR} · General Practice` });
    await expect(page.getByText('General Practice · E2E Fixture Clinic · 10-minute visits')).toBeVisible();

    // Today is selected by default and only lists slots that are still in the
    // future, so it may legitimately be empty or populated. Either way the grid
    // must render something real from GET .../slots?target_date=...
    await waitForSlots(page);
    const todayOffered = await offeredSlots(page);
    if (todayOffered.length === 0) {
      await expect(page.getByText('No availability on this day')).toBeVisible();
    } else {
      for (const slot of todayOffered) expect(slot.name).toMatch(SLOT_NAME);
    }

    // A day with real, bookable slots from GET .../slots?target_date=...
    await selectFirstOpenWeekday(page);
    await expect(slotGrid(page)).toBeVisible();

    const offered = await offeredSlots(page);
    expect(offered.length).toBeGreaterThan(0);
    for (const slot of offered) expect(slot.name).toMatch(SLOT_NAME);
    await expect(page.getByText(`${offered.length} open`)).toBeVisible();

    assertNoServiceErrors(errors);
  });

  test('patient can book an available appointment', async ({ page }) => {
    const errors = trackBrowserErrors(page);

    // Wait for the doctor's slots for the first day that still has availability.
    await openDoctor(page, `${FIXTURE_DOCTOR} · General Practice`);
    const day = await selectFirstOpenWeekday(page);
    const iso = isoForStripIndex(day.index);

    const time = await pickFirstOpenSlot(page);
    expect(time, `expected an open slot on ${day.label}`).not.toBeNull();
    await page.getByLabel('Reason').selectOption('General consultation');
    const confirm = page.getByRole('button', { name: 'Confirm booking' });
    await expect(confirm).toBeEnabled();
    await confirm.click();
    await expect(page.getByRole('heading', { name: 'Appointment confirmed' })).toBeVisible({ timeout: 15000 });
    await expect(page.getByText('Appointment booked.')).toBeVisible();

    // The confirmation screen is the real result of POST /api/v1/appointments.
    await expect(page).toHaveURL(/#\/book/);
    const details = page.locator('dl').first();
    const reference = (await details.getByText('Reference').locator('xpath=following-sibling::dd').innerText()).trim();
    expect(reference).toMatch(/^[0-9a-f-]{36}$/);
    await expect(details).toContainText(FIXTURE_DOCTOR);
    await expect(details).toContainText(time as string);
    await expect(page.getByRole('link', { name: 'View my appointments' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'Book another' })).toBeVisible();

    // ...and the appointment is really persisted for this day/time.
    const persisted = await page.evaluate(async ({ id }) => {
      const res = await fetch('/api/v1/appointments', { credentials: 'include' });
      const list = (await res.json()).appointments as Array<{ id: string; date: string; time: string; status: string }>;
      return list.find((a) => a.id === id) ?? null;
    }, { id: reference });
    expect(persisted).toMatchObject({ date: iso, status: 'Scheduled' });

    assertNoServiceErrors(errors);
  });

  test('patient cannot book an already occupied slot', async ({ page, browser }) => {
    // Two independent, authenticated patients in two separate browser contexts.
    const errorsA = trackBrowserErrors(page);
    const patientB = `patient.b.${Date.now()}@test.example`;

    const doctorLabel = `${FIXTURE_DOCTOR} · General Practice`;

    // 1-2. Patient A books a real slot through the real form/API.
    await openDoctor(page, doctorLabel);
    const day = await selectFirstOpenWeekday(page);
    const contestedIso = isoForStripIndex(day.index);
    const taken = await pickFirstOpenSlot(page);
    expect(taken, 'expected at least one open slot for the first booking').not.toBeNull();
    const bookedLabel = taken as string;
    const bookedTime = to24h(bookedLabel);
    await page.getByRole('button', { name: 'Confirm booking' }).click();
    await expect(page.getByRole('heading', { name: 'Appointment confirmed' })).toBeVisible();
    assertNoServiceErrors(errorsA);

    // 3. Patient B: a completely separate context => its own cookie jar.
    const contextB = await browser.newContext({ baseURL: test.info().project.use.baseURL });
    const pageB = await contextB.newPage();
    try {
      const errorsB = trackBrowserErrors(pageB);
      await registerSecondPatient(pageB, patientB);

      // 4-5. Same doctor and day: the contested slot is ABSENT from free slots.
      await openDoctor(pageB, doctorLabel);
      const sameDay = dateStrip(pageB).getByRole('radio', { name: day.label });
      await sameDay.click();
      await expect(sameDay).toHaveAttribute('aria-checked', 'true');
      await waitForSlots(pageB);
      const offeredNow = (await offeredSlots(pageB)).map((s) => s.name);
      expect(offeredNow).not.toContain(bookedLabel);
      await expect(
        slotGrid(pageB).getByRole('radio', { name: new RegExp(`^${escapeRegExp(bookedLabel)}(,|$)`) }),
      ).toHaveCount(0);

      // The wire payload agrees: the backend returns only free slots.
      const slotsPayload = await pageB.evaluate(async ({ doctor, iso }) => {
        const doctors = await (await fetch('/api/v1/doctors')).json();
        const match = doctors.doctors.find((d: { name: string }) => d.name === doctor);
        const res = await fetch(`/api/v1/appointments/doctors/${match.id}/slots?target_date=${iso}`, {
          credentials: 'include',
        });
        return { doctorId: match.id as string, slots: (await res.json()).slots as Array<{ time: string }> };
      }, { doctor: FIXTURE_DOCTOR, iso: contestedIso });
      expect(slotsPayload.slots.map((s) => s.time)).not.toContain(bookedTime);

      // 6-7. Patient B attempts the exact same doctor/time with a real session and
      // the real double-submit CSRF token read from the readable csrf_token cookie.
      const attempt = await pageB.evaluate(async ({ payload }) => {
        const csrf = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/)?.[1] ?? '';
        const res = await fetch('/api/v1/appointments', {
          method: 'POST',
          credentials: 'include',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
          body: JSON.stringify(payload),
        });
        let body: unknown = null;
        try { body = await res.json(); } catch { /* empty */ }
        return { status: res.status, csrfPresent: csrf.length > 0, body };
      }, { payload: { doctor_id: slotsPayload.doctorId, date: contestedIso, time: bookedTime, reason: 'General consultation', slot_minutes: 30 } });

      expect(attempt.csrfPresent, 'csrf_token cookie must be readable to send the header').toBe(true);
      expect(attempt.status, `expected 409, got ${attempt.status}: ${JSON.stringify(attempt.body)}`).toBe(409);
      expect(String((attempt.body as { detail?: string }).detail ?? '')).toMatch(/already booked/i);

      // The UI must not have created an appointment for Patient B either.
      await pageB.goto('#/patient/appointments', { waitUntil: 'domcontentloaded' });
      await expect(pageB.getByRole('heading', { name: 'My appointments' })).toBeVisible();
      await expect(pageB.getByText('No upcoming appointments')).toBeVisible();

      // 8. Verify in PostgreSQL: exactly one appointment occupies that exact slot.
      const dbCount = countAppointmentsForSlot({
        doctorId: slotsPayload.doctorId,
        iso: contestedIso,
        time24h: bookedTime,
      });
      expect(dbCount, `exactly one appointment must exist for ${contestedIso} ${bookedTime}`).toBe(1);

      assertNoServiceErrors(errorsB);
    } finally {
      await contextB.close();
    }
  });

  test('patient can view the newly booked appointment in appointment history', async ({ page }) => {
    const errors = trackBrowserErrors(page);

    await openDoctor(page, `${FIXTURE_DOCTOR} · General Practice`);
    const day = await selectFirstOpenWeekday(page);
    const iso = isoForStripIndex(day.index);

    const time = await pickFirstOpenSlot(page);
    expect(time, `expected an open slot on ${day.label}`).not.toBeNull();
    await page.getByLabel('Reason').selectOption('General consultation');
    await page.getByRole('button', { name: 'Confirm booking' }).click();
    await expect(page.getByRole('heading', { name: 'Appointment confirmed' })).toBeVisible({ timeout: 15000 });
    const details = page.locator('dl').first();
    const reference = (await details.getByText('Reference').locator('xpath=following-sibling::dd').innerText()).trim();

    // Navigate exactly as a patient would.
    await page.getByRole('link', { name: 'View my appointments' }).click();
    await expect(page.getByRole('heading', { name: 'My appointments' })).toBeVisible();

    const upcomingTab = page.getByRole('tab', { name: /Upcoming/ });
    await expect(upcomingTab).toHaveAttribute('aria-selected', 'true');

    const panel = page.getByRole('tabpanel', { name: /Upcoming/ });
    const card = panel.locator('article').filter({ hasText: FIXTURE_DOCTOR }).first();
    await expect(card).toBeVisible({ timeout: 15000 });
    await expect(card.getByRole('heading', { name: FIXTURE_DOCTOR })).toBeVisible();
    await expect(card.getByText('Scheduled', { exact: true })).toBeVisible();
    await expect(card).toContainText('General Practice');
    await expect(card).toContainText(time as string);

    // The status history is real server-stored history.
    await card.getByRole('button', { name: 'View status history' }).click();
    const history = card.locator('ol');
    await expect(history).toBeVisible();
    await expect(history).toContainText('Booked online');
    await expect(history).toContainText('Scheduled');

    // Same booking, same reference: re-read it from the API through the browser.
    const fromApi = await page.evaluate(async () => {
      const res = await fetch('/api/v1/appointments', { credentials: 'include' });
      return (await res.json()).appointments as Array<{ id: string; doctorId: string; date: string; time: string; status: string }>;
    });
    const match = fromApi.find((a) => a.id === reference);
    expect(match, 'booked appointment must be persisted server-side').toBeTruthy();
    expect(match).toMatchObject({ status: 'Scheduled', date: iso, time: to24h(time as string) });

    assertNoServiceErrors(errors);
  });
});

/** Convert a "9:30 AM" label back to the backend's "09:30" wire format. */
function to24h(label: string): string {
  const m = label.match(/^(\d{1,2}):(\d{2})\s?(AM|PM)$/);
  if (!m) throw new Error(`Unparseable slot label: ${label}`);
  let hour = Number(m[1]) % 12;
  if (m[3] === 'PM') hour += 12;
  return `${String(hour).padStart(2, '0')}:${m[2]}`;
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
