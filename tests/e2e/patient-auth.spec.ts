import { test, expect } from '@playwright/test';

test.describe.configure({ retries: 0 });

test.describe('Patient Registration and Login', () => {
  const patientPassword = 'Test1234!';
  const patientName = 'Test Patient';

  test('register patient successfully', async ({ page }) => {
    test.setTimeout(60000);
    const patientEmail = `patient.${Date.now()}@test.example`;
    await page.goto('#/register', { waitUntil: 'domcontentloaded' });
    
    // Verify we're on the registration page with tabs
    await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible({ timeout: 10000 });
    await expect(page.getByRole('tab', { name: 'Patient' })).toBeVisible({ timeout: 10000 });
    
    // Patient tab should be selected by default
    await expect(page.getByRole('tab', { name: 'Patient', selected: true })).toBeVisible({ timeout: 10000 });
    
    // Fill the registration form using getByLabel
    await page.getByLabel('Full name').fill(patientName);
    await page.getByLabel('Email address').fill(patientEmail);
    await page.getByLabel('Phone number').fill('+15550001');
    await page.getByLabel('Date of birth').fill('1990-01-01');
    
    // Select gender
    await page.getByLabel('Gender').selectOption('Other');
    
    // Wait for age to be calculated and displayed
    await expect(page.getByText('Age on record:')).toBeVisible({ timeout: 10000 });
    
    await page.getByLabel('Password').fill(patientPassword);
    
    // Submit
    await page.getByRole('button', { name: 'Create patient account' }).click();
    
    // Should redirect to patient dashboard
    await expect(page).toHaveURL(/\/patient/, { timeout: 15000 });
    await expect(page.getByRole('heading', { name: /Welcome back/ })).toBeVisible({ timeout: 10000 });
    
    // Store email for subsequent tests
    test.info().annotations.push({ type: 'test-email', description: patientEmail });
  });

  test('login with registered patient', async ({ page }) => {
    test.setTimeout(60000);
    // For this test, we'll register a new user and then log in
    const patientEmail = `patient.${Date.now()}@test.example`;
    const patientName = 'Test Patient';
    
    // First register
    await page.goto('#/register', { waitUntil: 'domcontentloaded' });
    await page.getByLabel('Full name').fill(patientName);
    await page.getByLabel('Email address').fill(patientEmail);
    await page.getByLabel('Phone number').fill('+15550001');
    await page.getByLabel('Date of birth').fill('1990-01-01');
    await page.getByLabel('Gender').selectOption('Other');
    await page.getByLabel('Password').fill('Test1234!');
    await page.getByRole('button', { name: 'Create patient account' }).click();
    
    await expect(page).toHaveURL(/\/patient/, { timeout: 15000 });
    
    // Now log out
    await page.getByRole('button', { name: 'Sign out' }).click();
    await expect(page).toHaveURL(/\/login/, { timeout: 10000 });
    
    // Now log back in
    await page.goto('#/login', { waitUntil: 'domcontentloaded' });
    await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible({ timeout: 10000 });
    
    await page.getByLabel('Email address').fill(patientEmail);
    await page.getByLabel('Password').fill('Test1234!');
    await page.getByRole('button', { name: 'Sign in' }).click();
    
    // Should redirect to patient dashboard
    await expect(page).toHaveURL(/\/patient/, { timeout: 15000 });
    await expect(page.getByRole('heading', { name: /Welcome back/ })).toBeVisible({ timeout: 10000 });
  });

  test('reject duplicate patient registration', async ({ page }) => {
    test.setTimeout(60000);
    const patientEmail = `patient.${Date.now()}@test.example`;
    const patientPassword = 'Test1234!';
    await page.goto('#/register', { waitUntil: 'domcontentloaded' });
    
    // Patient tab should be selected by default
    await expect(page.getByRole('tab', { name: 'Patient', selected: true })).toBeVisible({ timeout: 10000 });
    
    await page.getByLabel('Full name').fill('Test Patient');
    await page.getByLabel('Email address').fill(patientEmail);
    await page.getByLabel('Phone number').fill('+15550001');
    await page.getByLabel('Date of birth').fill('1990-01-01');
    await page.getByLabel('Gender').selectOption('Other');
    await page.getByLabel('Password').fill(patientPassword);
    
    await page.getByRole('button', { name: 'Create patient account' }).click();
    
    await expect(page).toHaveURL(/\/patient/, { timeout: 15000 });
    
    // Now try to register again with same email
    await page.goto('#/register', { waitUntil: 'domcontentloaded' });
    
    await page.getByLabel('Full name').fill('Duplicate Patient');
    await page.getByLabel('Email address').fill(patientEmail);
    await page.getByLabel('Phone number').fill('+15550002');
    await page.getByLabel('Date of birth').fill('1990-01-01');
    await page.getByLabel('Gender').selectOption('Other');
    await page.getByLabel('Password').fill(patientPassword);
    
    await page.getByRole('button', { name: 'Create patient account' }).click();
    
    // Should show error about email already registered
    await expect(page.getByText('Email already registered')).toBeVisible({ timeout: 10000 });
  });
});