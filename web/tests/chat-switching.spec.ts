import { expect, Page, test } from '@playwright/test';

/* Owner 2026-12-23: "if I'll go to another chat, it will understand I am in the other chat". Each chat keeps its own messages and
   memory, also when the person moves to another chat while an answer is still being written. Sign-in is real; the chat API is
   stubbed so the timing is exact. Needs a running local stack and web/.env.visual. */
const A = '00000000-0000-4000-8000-00000000000a', B = '00000000-0000-4000-8000-00000000000b', NEW = '00000000-0000-4000-8000-00000000000c';
const at = new Date().toISOString();
const pair = (q: string, a: string) => [{ role: 'user', content: { text: q }, created_at: at }, { role: 'assistant', content: { kind: 'ask', question: q, answer: a, sources: [] }, created_at: at }];

async function open(page: Page) {
  const store: Record<string, unknown[]> = { [A]: pair('question in A', 'answer in A'), [B]: pair('question in B', 'answer in B') };
  const asked: { question: string; conversation_id?: string }[] = [];
  const release: (() => void)[] = [];                     // each ask waits until the test lets it finish
  const slow: Record<string, Promise<void>> = {};         // chats that load slowly
  await page.route(/\/v1\/chats(\?.*)?$/, r => r.fulfill({ json: { chats: Object.keys(store).map(id => ({ id, title: 'chat ' + id.slice(-1), updated_at: at })) } }));
  await page.route(/\/v1\/chats\/[0-9a-f-]{36}$/, async r => {
    const id = r.request().url().slice(-36);
    await slow[id];
    await r.fulfill({ json: { id, title: 'chat ' + id.slice(-1), department_id: null, messages: store[id] } }).catch(() => {});
  });
  await page.route('**/v1/ask', async r => {
    const body = r.request().postDataJSON(); asked.push(body);
    await new Promise<void>(ok => release.push(ok));
    const id = body.conversation_id || NEW, answer = 'reply to ' + body.question;
    store[id] = [...(store[id] || []), ...pair(body.question, answer)];
    await r.fulfill({ json: { answer, confidence: 'general', sources: [], conversation_id: id, query_id: null } });
  });
  const user = process.env.QA_EMPLOYEE_USER, password = process.env.QA_PASSWORD;
  if (!user || !password) throw new Error('Set QA_EMPLOYEE_USER and QA_PASSWORD (environment or web/.env.visual).');
  await page.goto('/');
  await page.locator('#lid').fill(user);
  await page.locator('#lpw').fill(password);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.locator('#q')).toBeVisible();
  const go = (id: string | null) => page.evaluate(i => { location.hash = i ? '#/chat/' + i : '#/ask'; }, id);
  const send = async (t: string) => { await page.locator('#q').fill(t); await page.locator('#q').press('Enter'); };
  const text = (t: string) => page.getByText(t, { exact: true });
  return { asked, release, slow, go, send, text };
}

test.beforeEach(({ page }) => { test.setTimeout(45_000); page.setDefaultTimeout(12_000); });

test('an answer that arrives after moving to another chat stays in its own chat', async ({ page }) => {
  const t = await open(page);
  await t.go(A); await expect(t.text('answer in A')).toBeVisible();
  await t.send('late question'); await expect.poll(() => t.release.length).toBe(1);
  await t.go(B); await expect(t.text('answer in B')).toBeVisible();
  t.release[0](); await page.waitForTimeout(400);
  await expect(t.text('answer in B')).toBeVisible();
  await expect(t.text('reply to late question')).toHaveCount(0);
  await t.send('next one'); await expect.poll(() => t.asked.length).toBe(2);
  expect(t.asked[1].conversation_id).toBe(B);
  t.release[1](); await expect(t.text('reply to next one')).toBeVisible();
  await t.go(A); await expect(t.text('reply to late question')).toBeVisible();          // saved where it was asked
  await expect(t.text('reply to next one')).toHaveCount(0);
});

test('a new chat answered after moving away does not take over the open chat', async ({ page }) => {
  const t = await open(page);
  await t.send('brand new'); await expect.poll(() => t.release.length).toBe(1);
  await t.go(B); await expect(t.text('answer in B')).toBeVisible();
  t.release[0](); await page.waitForTimeout(400);
  expect(page.url()).toContain(B);
  await t.send('still in B'); await expect.poll(() => t.asked.length).toBe(2);
  expect(t.asked[1].conversation_id).toBe(B);
});

test('"New chat" pressed while waiting starts with no memory of the old chat', async ({ page }) => {
  const t = await open(page);
  await t.go(A); await expect(t.text('answer in A')).toBeVisible();
  await t.send('late question'); await expect.poll(() => t.release.length).toBe(1);
  await page.getByRole('button', { name: 'New chat' }).first().click();
  await expect(page.getByRole('heading', { name: 'Ask Quixotic AI' })).toBeVisible();
  t.release[0](); await page.waitForTimeout(400);
  await expect(t.text('reply to late question')).toHaveCount(0);
  await t.send('fresh start'); await expect.poll(() => t.asked.length).toBe(2);
  expect(t.asked[1].conversation_id).toBeUndefined();
});

test('a slow chat that finishes loading late does not replace the one opened after it', async ({ page }) => {
  const t = await open(page);
  let loaded = () => {}; t.slow[A] = new Promise<void>(ok => { loaded = ok; });
  await t.go(A); await page.waitForTimeout(200); await t.go(B);
  await expect(t.text('answer in B')).toBeVisible();
  loaded(); await page.waitForTimeout(400);
  await expect(t.text('answer in B')).toBeVisible();
  await t.send('to B'); await expect.poll(() => t.asked.length).toBe(1);
  expect(t.asked[0].conversation_id).toBe(B);
});

test('coming back before the answer is ready shows it when it arrives', async ({ page }) => {
  const t = await open(page);
  await t.go(A); await expect(t.text('answer in A')).toBeVisible();
  await t.send('late question'); await expect.poll(() => t.release.length).toBe(1);
  await t.go(B); await expect(t.text('answer in B')).toBeVisible();
  await t.go(A); await expect(t.text('answer in A')).toBeVisible();
  t.release[0](); await expect(t.text('reply to late question')).toBeVisible();
});
