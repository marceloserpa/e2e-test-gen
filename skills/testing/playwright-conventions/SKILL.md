---
name: playwright-conventions
description: Rules for writing Playwright TypeScript e2e tests from a feature spec (task.md) in this project. Use before writing or fixing any file under /e2e.
---

# Playwright test conventions

## File and structure

- One spec file per feature: `/e2e/<feature>.spec.ts`, where `<feature>` is the spec folder name (`/specs/add-todo/task.md` → `/e2e/add-todo.spec.ts`).
- One `test.describe` named after the spec title, and one `test` covering the scenario.
- **One `test.step` per acceptance criterion**, with the criterion text copied exactly as the step title. Results are mapped back to the spec by this title.
- Start every test with `await page.goto('/')`. `baseURL` is set in `playwright.config.ts`; never hard-code `http://localhost:3000`.
- Each test sets up its own data. Never depend on another test or on data left over from exploration.

## Locators (in this order of preference)

1. `page.getByRole(role, { name })`: buttons, textboxes, checkboxes, list items, headings.
2. `page.getByLabel(...)`: form fields with an `aria-label` or a `<label>`.
3. `page.getByText(...)`: non-interactive text.
4. `page.getByTestId(...)`: only if the element has a `data-testid`.

Never use CSS selectors, XPath, `nth-child`, or snapshot refs such as `e21`. Refs only exist inside one browser session.

When the `browser` tool prints a "Ran Playwright code" block, its locators are a good starting point: copy them.

Scope locators when names repeat, e.g. `page.getByRole('listitem').filter({ hasText: 'Buy milk' })`.

## Assertions

- Use assertions that wait automatically: `await expect(locator).toBeVisible()`, `toHaveText`, `toHaveCount`, `toBeChecked`.
- To check order, assert the whole list at once: `await expect(page.getByRole('listitem')).toHaveText(['A', 'B'])`.
- Never use `page.waitForTimeout`. Never wrap assertions in try/catch.

## Evidence

At the end of each step, attach a screenshot:

```ts
await test.step('verify both todos are listed in that order', async () => {
  // ...actions and assertions...
  await test.info().attach('verify both todos are listed in that order', {
    body: await page.screenshot(),
    contentType: 'image/png',
  });
});
```

## Fixing a failing test

- First decide whose bug it is. If the app does not do what the acceptance criterion says, that is an **app bug**: report it and do not change the assertion to match the wrong behavior.
- Fix only test problems: wrong locator, missing wait for a state, wrong test data.
- Never weaken an assertion (e.g. replace `toHaveText` with `toBeVisible`) just to make a test pass.

## App-specific notes

- In dev mode the page has a "Open Next.js Dev Tools" button and a badge. Ignore them; never interact with them.
- Todos are stored in `localStorage`. Every Playwright test gets a fresh browser context, so each test starts with an empty list.
