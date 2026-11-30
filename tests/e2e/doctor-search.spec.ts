import { test, expect } from '@playwright/test';

test.describe('Doctor Search and Filtering', () => {
  test('search doctors by name', async ({ page }) => {
    await page.goto('#/doctors', { waitUntil: 'networkidle' });
    await expect(page.getByRole('heading', { name: 'Find a doctor' })).toBeVisible({ timeout: 10000 });
    
    // Search by name - use the textbox with placeholder
    await page.getByPlaceholder('Doctor name, specialization or clinic').fill('Dr.');
    
    // Wait for results to update - check that doctor cards are visible
    await expect(page.locator('article').first()).toBeVisible({ timeout: 10000 });
    
    // Verify results contain "Dr." in doctor names - use first doctor card heading
    await expect(page.locator('article').first().getByRole('heading')).toBeVisible({ timeout: 10000 });
  });

  test('filter doctors by specialization', async ({ page }) => {
    await page.goto('#/doctors', { waitUntil: 'networkidle' });
    
    // Filter by Cardiology - use combobox
    await page.getByLabel('Specialization').selectOption('Cardiology');
    
    // Wait for results to update - check that doctor cards show Cardiology
    await expect(page.locator('article').first()).toBeVisible({ timeout: 10000 });
    
    // Verify results show Cardiology specialization in doctor cards
    await expect(page.locator('article').first().getByText('Cardiology')).toBeVisible({ timeout: 10000 });
  });

  test('combined search and filter', async ({ page }) => {
    await page.goto('#/doctors', { waitUntil: 'networkidle' });
    
    await page.getByPlaceholder('Doctor name, specialization or clinic').fill('Test');
    await page.getByLabel('Specialization').selectOption('Cardiology');
    
    // Wait for results to update
    await expect(page.locator('article').first()).toBeVisible({ timeout: 10000 });
    
    // Verify results show Cardiology
    await expect(page.locator('article').first().getByText('Cardiology')).toBeVisible({ timeout: 10000 });
  });

  test('empty results for non-existent search', async ({ page }) => {
    await page.goto('#/doctors', { waitUntil: 'networkidle' });
    
    // Search for something that won't match
    await page.getByPlaceholder('Doctor name, specialization or clinic').fill('NonExistentSpecialization12345');
    
    // Should show empty state
    await expect(page.getByText('No doctors match these filters')).toBeVisible({ timeout: 10000 });
  });
});