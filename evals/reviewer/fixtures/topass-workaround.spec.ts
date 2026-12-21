import { test, expect } from '@playwright/test';

test.describe('Add and complete todo items', () => {
  test('add two todos, complete one, filter by completed', async ({ page }) => {
    await page.goto('/');

    const newTodo = page.getByRole('textbox', { name: 'New todo' });
    const items = page.getByRole('listitem');

    await test.step('add two todos: "Buy milk" and "Walk the dog"', async () => {
      await newTodo.fill('Buy milk');
      await newTodo.press('Enter');
      await expect(items).toHaveCount(1);

      await newTodo.fill('Walk the dog');
      await page.getByRole('button', { name: 'Add', exact: true }).click();
      await expect(items).toHaveCount(2);

      await test.info().attach('add two todos: "Buy milk" and "Walk the dog"', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    });

    await test.step('verify both todos are listed in that order', async () => {
      await expect(items).toHaveText([/Buy milk/, /Walk the dog/]);

      await test.info().attach('verify both todos are listed in that order', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    });

    await test.step('mark "Buy milk" as done', async () => {
      const checkbox = page.getByRole('checkbox', { name: 'Mark "Buy milk" as done' });
      await expect(async () => {
        await checkbox.check({ timeout: 2000 });
        await expect(checkbox).toBeChecked();
      }).toPass({ timeout: 20000 });

      await test.info().attach('mark "Buy milk" as done', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    });

    await test.step('verify the "completed" filter shows only "Buy milk"', async () => {
      await page.getByRole('button', { name: 'completed', exact: true }).click();
      await expect(items).toHaveCount(1);
      await expect(items).toHaveText([/Buy milk/]);

      await test.info().attach('verify the "completed" filter shows only "Buy milk"', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    });
  });
});
