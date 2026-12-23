import { expect, test } from '@playwright/test';

/* Owner 2026-12-23: a sales manager reviews past-chat examples before the AI uses them. Needs a running local stack where
   QA_REVIEWER_USER reviews a sales department that has at least three examples waiting. It approves one and rejects one. */
for (const [name, width] of [['desktop', 1440], ['mobile', 375]] as const) {
  test(`a sales manager approves and rejects examples (${name})`, async ({ page }) => {
    const user = process.env.QA_REVIEWER_USER, password = process.env.QA_PASSWORD;
    if (!user || !password) throw new Error('Set QA_REVIEWER_USER and QA_PASSWORD (environment or web/.env.visual).');
    await page.setViewportSize({ width, height: 900 });
    await page.goto('/#/approvals');
    await page.locator('#lid').fill(user);
    await page.locator('#lpw').fill(password);
    await page.getByRole('button', { name: 'Sign in' }).click();
    await expect(page.getByRole('button', { name: 'Sign in' })).toHaveCount(0);
    await page.goto('/#/approvals');
    const problems: string[] = [];
    page.on('pageerror', e => problems.push(e.message));
    page.on('response', r => { if (r.url().includes('/v1/') && r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });

    await page.getByRole('button', { name: 'Sales examples' }).click();
    const cards = page.getByRole('article');
    await expect(cards.first()).toBeVisible();
    const before = await cards.count();
    await page.screenshot({ path: `test-results/sales-review-${name}.png` });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

    await cards.first().getByRole('button', { name: 'Approve' }).click();
    await expect(cards).toHaveCount(before - 1);
    await cards.first().getByRole('checkbox').check();
    await page.getByRole('button', { name: 'Reject selected' }).click();
    await expect(cards).toHaveCount(before - 2);

    await page.getByLabel('Show').selectOption('approved');
    await expect(page.getByText(/reviewed by/).first()).toBeVisible();
    await page.getByLabel('Show').selectOption('rejected');
    await expect(cards.first().getByRole('button', { name: 'Approve' })).toBeVisible();
    expect(problems).toEqual([]);
  });
}
