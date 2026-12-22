import { expect, test } from '@playwright/test';

/* Owner 2026-12-22 get-to-know-you questions: the reply always comes, two questions are suggested, saved answers shape the next
   reply and are not asked again, and an upset client is helped first. Needs a running local stack and web/.env.visual. */
test('fresh seller: reply first, two questions, answers saved once, upset client helped first', async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(15_000);
  const user = process.env.QA_EMPLOYEE_USER, password = process.env.QA_PASSWORD;
  if (!user || !password) throw new Error('Set QA_EMPLOYEE_USER and QA_PASSWORD (environment or web/.env.visual).');
  await page.goto('/');
  await page.locator('#lid').fill(user);
  await page.locator('#lpw').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'Ask Quixotic AI' })).toBeVisible();
  const problems: string[] = [];
  page.on('pageerror', e => problems.push(e.message));
  page.on('response', r => { if (r.url().includes('/v1/') && r.status() >= 400) problems.push(`${r.status()} ${r.url()}`); });

  const name = `E2E ${Date.now()}`;
  const send = async (text: string) => { await page.locator('#q').fill(text); await page.locator('#q').press('Enter'); };
  const card = page.getByRole('region', { name: 'About this client' });
  const copies = card.getByRole('button', { name: 'Copy question' });

  // no client chosen: the reply still comes, with two questions
  await send('Client asked for a logo, what should I reply?');
  await expect(page.getByRole('button', { name: 'Copy message' }).last()).toBeVisible({ timeout: 90_000 });
  await expect(copies).toHaveCount(2);

  // choose (add) the client
  await card.getByRole('button', { name: 'Choose client' }).click();
  await page.getByLabel('Client name or Discord name').fill(name);
  const dept = page.getByRole('dialog').getByLabel('Department');
  await expect(page.getByRole('dialog').getByRole('button', { name: /^Add/ })).toBeVisible();
  if (await dept.count()) await dept.selectOption({ index: 1 });
  await page.getByRole('dialog').getByRole('button', { name: /^Add/ }).click();
  await expect(card.getByText(`Have you asked ${name}`)).toBeVisible();
  // the card is above the message box, not hidden behind it
  await expect.poll(async () => { const c = await card.boundingBox(), q = await page.locator('#q').boundingBox(); return c!.y + c!.height <= q!.y; }).toBe(true);
  await page.screenshot({ path: 'test-results/client-1-not-asked.png' });

  // "Not yet": asked once, the two questions stay
  await card.getByRole('button', { name: 'Not yet' }).click();
  await expect(card.getByText(`Have you asked ${name}`)).toHaveCount(0);
  await expect(copies).toHaveCount(2);

  // save one answer by hand and one found in a pasted chat
  await card.getByRole('button', { name: 'Add answer' }).first().click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: 'Quick version' }).click();
  await dialog.getByLabel('What they said: Message length').fill('quick version pls');
  await dialog.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(dialog.getByRole('button', { name: 'Change' })).toHaveCount(1);
  await dialog.getByText('Find the answers in a chat').click();
  await dialog.getByLabel('Chat with the client').fill('client: hey\nclient: i stream valorant on twitch');
  await dialog.getByRole('button', { name: 'Find answers' }).click();
  await expect(dialog.getByLabel('What they said: What and where they stream')).toHaveValue(/twitch/i, { timeout: 60_000 });
  await dialog.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(dialog.getByRole('button', { name: 'Change' })).toHaveCount(2);
  // MBTI: only a "seems to lean" hint with the client's words, and a type is not accepted as an answer
  const unwind = dialog.getByText('How do you unwind after a stream').locator('xpath=ancestor::div[contains(@class,"border")][1]');
  await unwind.getByRole('button', { name: 'Add answer' }).click();
  await unwind.getByRole('button', { name: 'Quiet time' }).click();
  await unwind.getByLabel('What they said: How they unwind').fill('im an INFJ');
  await unwind.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(unwind.getByText('leave out the personality type')).toBeVisible();
  problems.splice(0, 1);                               // that one refusal (422) is expected
  await unwind.getByLabel('What they said: How they unwind').fill('just me and my cat');
  await unwind.getByRole('button', { name: 'Save', exact: true }).click();
  await dialog.getByText('How they seem to lean').click();
  await expect(dialog.getByText(/Seems to lean I: quiet time to think.*just me and my cat/)).toBeVisible();
  await expect(dialog.getByText('never saved about the client')).toBeVisible();
  await expect(dialog.getByText(/Seems to lean/)).toHaveCount(1);      // nothing is claimed for the letters without an answer
  await page.screenshot({ path: 'test-results/client-2-notes.png' });
  await page.keyboard.press('Escape');
  await expect(card.getByText('Keep it short')).toBeVisible();

  // next reply: answered questions are not suggested again
  await send('What do I say next?');
  await expect(page.getByRole('button', { name: 'Copy message' })).toHaveCount(2, { timeout: 90_000 });
  await expect(card).toHaveCount(1);
  await expect(copies).toHaveCount(2);
  await expect(card.getByText('quick version or all the details')).toHaveCount(0);
  await expect(card.getByText('What do you stream')).toHaveCount(0);
  await page.screenshot({ path: 'test-results/client-3-partly.png' });

  // the client is remembered when the chat is opened again
  await page.reload();
  await expect(card.getByText('Keep it short')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole('button', { name: 'Stop using this client' })).toBeVisible();

  // upset client: help first
  await send('Now the client is very angry because the order is late');
  await expect(card.getByText('They sound upset')).toBeVisible({ timeout: 90_000 });
  await expect(copies).toHaveCount(0);

  // phone width: nothing runs off the screen
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await page.screenshot({ path: 'test-results/client-4-phone.png' });
  expect(problems).toEqual([]);
});
