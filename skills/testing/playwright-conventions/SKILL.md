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

## Playwright best practices

- Every assertion retries: assert on the locator (`await expect(items).toHaveCount(2)`), never on a value you read once (`expect(await items.count()).toBe(2)`, `expect(await el.isVisible()).toBe(true)`, `expect(await el.textContent())...`).
- Wait for states through actions and web-first assertions. No `waitForSelector`, `waitForLoadState('networkidle')`, `waitForTimeout` or polling loops.
- No legacy element handles: no `page.$`, `page.$$`, `elementHandle`, `page.evaluate` to click or read the DOM.
- No `force: true`, and no `.first()` / `.nth()` to dodge an ambiguous locator: make the locator unique instead.
- No conditional logic (`if`, `try/catch`) deciding what the test checks. A test does the same thing on every run.
- Don't change timeouts per assertion or per test to make a slow step pass; find what it waits for.
- Name a locator once with `const` when it is used more than once; keep locators next to the step that first needs them.
- No `test.only`, no `test.skip` or `test.fixme` left in a generated test, no `console.log`.

## TypeScript practices

- `await` every Playwright call that returns a promise (actions, `expect(locator)…`, `test.step`, `page.goto`). A missing `await` is a floating promise: the test moves on before the action happens, and failures are lost.
- No `any`, no `as` casts, no non-null assertions (`!`), no `@ts-ignore` / `@ts-expect-error`.
- `const` by default; `let` only for a variable that is reassigned. Never `var`.
- No unused imports, variables or parameters, and no commented-out code.
- Import only from `@playwright/test`. Use `import { test, expect } from '@playwright/test'`, not `require`.
- Helpers (if any) have typed parameters and return types, e.g. `async function addTodo(page: Page, title: string): Promise<void>`.
- Strings in one consistent quote style; template literals only when interpolating.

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
