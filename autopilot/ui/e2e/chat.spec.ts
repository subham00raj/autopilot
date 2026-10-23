import { test, expect } from '@playwright/test';
const url = '/#token=browser-test-token';
test('streaming, tools, approvals, edits and responsive layouts', async ({
  page,
}) => {
  const errors: string[] = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(url);
  await expect(
    page.getByRole('heading', { name: 'What are we working on?' }),
  ).toBeVisible();
  await page.screenshot({
    path: 'test-results/desktop-empty.png',
    fullPage: true,
  });
  await page
    .getByRole('textbox', { name: 'Message Autopilot' })
    .fill('write a greeting script');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await expect(
    page.getByRole('dialog', { name: 'Tool approval' }),
  ).toBeVisible();
  await expect(
    page.getByRole('dialog', { name: 'Tool approval' }),
  ).toContainText('+print("Hello, Autopilot")');
  await page.screenshot({
    path: 'test-results/desktop-approval.png',
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Approve action' }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  await expect(
    page.getByText('Everything is saved in this conversation.'),
  ).toBeVisible();
  await page.getByRole('button', { name: /write_file/ }).click();
  await expect(page.getByText('Wrote greeting.py')).toBeVisible();
  await page.screenshot({
    path: 'test-results/desktop-conversation.png',
    fullPage: true,
  });
  await page
    .getByRole('button', { name: 'Edit message and branch' })
    .first()
    .click();
  await page
    .getByRole('textbox', { name: 'Message Autopilot' })
    .fill('review the code');
  await page.getByRole('button', { name: 'Send edited message' }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  await expect(
    page.getByRole('combobox', { name: 'Conversation branch' }),
  ).toBeVisible();
  await page
    .getByRole('button', { name: 'Regenerate response' })
    .last()
    .click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  await page.reload();
  await expect(
    page.getByText('Everything is saved in this conversation.'),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({
    path: 'test-results/mobile-conversation.png',
    fullPage: true,
  });
  const sendBounds = await page
    .getByRole('button', { name: 'Send message', exact: true })
    .boundingBox();
  expect(sendBounds!.x + sendBounds!.width).toBeLessThanOrEqual(390);

  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await page.getByRole('button', { name: 'Open sidebar' }).click();
  await expect(
    page.getByRole('button', { name: 'New conversation', exact: true }),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Switch to dark theme' }).click();
  await page
    .getByRole('button', { name: 'Close sidebar', exact: true })
    .click();
  await page.screenshot({
    path: 'test-results/mobile-dark.png',
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
test('deny, cancel a running subprocess and reconnect a stream', async ({
  page,
}) => {
  await page.goto(url);
  await page
    .getByRole('textbox', { name: 'Message Autopilot' })
    .fill('write denied');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await page.getByRole('button', { name: 'Deny', exact: true }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  await page.getByRole('textbox', { name: 'Message Autopilot' }).fill('sleep');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await page.getByRole('button', { name: 'Approve action' }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Stop response' }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  await page
    .getByRole('textbox', { name: 'Message Autopilot' })
    .fill('long response');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).toBeVisible();
  await page.reload();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).toBeVisible();
  await page.getByRole('button', { name: 'Stop response' }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
});

test('virtualizes 520 messages and keeps compact controls in bounds', async ({
  page,
  request,
}) => {
  const seeded = await request.post('/__test/large', {
    headers: { Authorization: 'Bearer browser-test-token' },
  });
  expect(seeded.ok()).toBeTruthy();
  await page.goto(url);
  await expect(
    page.getByRole('heading', { name: 'Long conversation' }),
  ).toBeVisible();
  await expect
    .poll(() => page.locator('article.message').count())
    .toBeLessThan(40);
  const scroller = page.getByTestId('transcript');
  await scroller.evaluate((node) => (node.scrollTop = 0));
  await expect(page.getByText('Question 0', { exact: true })).toBeVisible();
  await scroller.evaluate((node) => (node.scrollTop = node.scrollHeight));
  await expect(
    page.getByText('Response 259: This is a persisted conversation message.'),
  ).toBeVisible();
  await page.setViewportSize({ width: 320, height: 568 });
  const input = page.getByRole('textbox', { name: 'Message Autopilot' });
  await input.fill('write mobile approval');
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  const approval = page.getByRole('dialog', { name: 'Tool approval' });
  await expect(approval).toBeVisible();
  const approve = page.getByRole('button', { name: 'Approve action' });
  const bounds = await approve.boundingBox();
  expect(bounds!.x).toBeGreaterThanOrEqual(0);
  expect(bounds!.x + bounds!.width).toBeLessThanOrEqual(320);
  expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(568);
  await page.screenshot({
    path: 'test-results/mobile-approval.png',
    fullPage: true,
  });
  await page.getByRole('button', { name: 'Deny', exact: true }).click();
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
});

test('token gate and model settings work without exposing the token in the URL', async ({
  page,
}) => {
  await page.goto('/');
  await expect(page.getByLabel('Local access token')).toBeVisible();
  await page.getByLabel('Local access token').fill('incorrect');
  await page.getByRole('button', { name: 'Connect', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText(
    'Local access token required',
  );
  await page.getByLabel('Local access token').fill('browser-test-token');
  await page.getByRole('button', { name: 'Connect', exact: true }).click();
  await page.getByRole('button', { name: 'llama3.2', exact: true }).click();
  await expect(
    page.getByRole('dialog', { name: 'Model connection' }),
  ).toBeVisible();
  await page.getByLabel('Model', { exact: true }).fill('fixture-v2');
  await page.getByRole('button', { name: 'Done', exact: true }).click();
  await page
    .getByRole('textbox', { name: 'Message Autopilot' })
    .fill('use another model');
  const sent = page.waitForRequest(
    (r) => r.method() === 'POST' && r.url().endsWith('/runs'),
  );
  await page.getByRole('button', { name: 'Send message', exact: true }).click();
  expect((await sent).postDataJSON().model).toBe('fixture-v2');
  await expect(
    page.getByRole('button', { name: 'Stop response' }),
  ).not.toBeVisible();
  const download = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export conversation' }).click();
  expect((await download).suggestedFilename()).toBe(
    'autopilot-conversation.json',
  );
  expect(page.url()).not.toContain('browser-test-token');
});
