import { test, expect, type Page } from './clock.ts';
import { checkPage, isPhone, setAccountTheme } from './a11y.ts';
import { call, stamp } from './helpers.ts';

// The Household page (0.10), against the real server. Runs in the "phone 0.10 household page" and
// "desktop 0.10 household page" projects, signed in as the test admin. (household.spec.ts is
// Settings › People, which is older.)

test.beforeEach(async ({ page }) => {
  await setAccountTheme(page, 'auto');
});

/** A Home place with one not-food item in it, running low when `low`. */
async function homeItem(page: Page, low: boolean) {
  const tag = stamp();
  const place = `Bathroom ${tag}`;
  const name = `Soap ${tag}`;
  const made = await call(page, 'POST', '/places', { name: place, kind: 'cupboard', area: 'home' });
  const food = (
    await call(page, 'POST', '/foods', { name, counted_as: 'count', not_food: true, place_id: made.id })
  ).food;
  await call(page, 'POST', '/stock', { food_id: food.id, amount: { amount: 2, unit: 'count' }, place_id: made.id });
  if (low) await call(page, 'PATCH', `/foods/${food.id}`, { running_low_at: { amount: 5, unit: 'count' } });
  return { place, name };
}

test('a Home place’s item shows on Household and not on Pantry', async ({ page }) => {
  const { place, name } = await homeItem(page, false);

  await page.goto('/household');
  await expect(page.getByRole('heading', { name: 'Household', level: 1 })).toBeVisible();
  await expect(page.getByRole('heading', { name: place })).toBeVisible();
  await expect(page.getByText(name, { exact: true })).toBeVisible();
  await expect(page.getByRole('group', { name: 'Filter' }).getByRole('button')).toHaveText([
    'All',
    /^Running low/,
    'Staples',
  ]);
  await checkPage(page);

  await page.goto('/pantry');
  await page
    .getByRole('searchbox', { name: isPhone(page) ? 'Search pantry' : 'Find in pantry' })
    .fill(name);
  await expect(page.getByText(name)).toHaveCount(0);
});

test('running low shows “+ List”, and it adds the item to the shopping list', async ({ page }) => {
  const { name } = await homeItem(page, true);

  await page.goto('/household');
  await page.getByRole('group', { name: 'Filter' }).getByRole('button', { name: /^Running low/ }).click();
  await expect(page.getByText(name, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: `Add ${name} to the shopping list` }).click();
  await expect(page.getByRole('button', { name: `${name}, on the shopping list` })).toBeVisible();

  await page.goto('/shopping');
  await expect(page.getByText(name).first()).toBeVisible();
});

test('the way in: the phone’s Home tab, the computer’s Household entry', async ({ page }) => {
  await homeItem(page, false);
  await page.goto('/pantry');
  if (isPhone(page)) {
    const tabs = page.locator('.tabbar-slot').getByRole('navigation', { name: 'Main' });
    await expect(tabs.getByRole('link')).toHaveText(['Today', 'Plan', 'Shop', 'Pantry', 'Home', 'Recipes']);
    await tabs.getByRole('link', { name: 'Home', exact: true }).click();
    await expect(tabs.getByRole('link', { name: 'Home', exact: true })).toHaveAttribute('aria-current', 'page');
  } else {
    const sidebar = page.getByRole('complementary', { name: 'Sidebar' }).getByRole('navigation', { name: 'Main' });
    // Pantry, Ingredients, Household: in that order (the sidebar's links may still be arriving).
    await expect
      .poll(async () => {
        const names = (await sidebar.getByRole('link').allTextContents()).map((t) => t.trim().replace(/\s.*$/, ''));
        const at = names.indexOf('Pantry');
        return at < 0 ? [] : names.slice(at, at + 3);
      })
      .toEqual(['Pantry', 'Ingredients', 'Household']);
    await sidebar.getByRole('link', { name: /^Household/ }).click();
    await expect(sidebar.getByRole('link', { name: /^Household/ })).toHaveAttribute('aria-current', 'page');
  }
  await expect(page).toHaveURL(/\/household$/);
  await expect(page.getByRole('heading', { name: 'Household', level: 1 })).toBeVisible();
});

test('phones: the six tabs fit at 320 px wide, and at 200% text, with no label overlapping or wrapping', async ({ page }) => {
  test.skip(!isPhone(page), 'the bottom tabs are a phone thing');
  await page.setViewportSize({ width: 320, height: 640 });
  for (const size of ['100%', '200%']) {
    await page.goto('/household');
    await page.evaluate((s) => (document.documentElement.style.fontSize = s), size);
    const tabs = page.getByRole('navigation', { name: 'Main' });
    await expect(tabs.getByRole('link', { name: 'Recipes' })).toBeVisible();
    const labels = await tabs.locator('a span').evaluateAll((spans) =>
      spans.map((span) => {
        const range = document.createRange();
        range.selectNodeContents(span);
        const { left, right } = range.getBoundingClientRect();
        const link = span.closest('a')!.getBoundingClientRect();
        return {
          text: span.textContent,
          left,
          right,
          lines: range.getClientRects().length,
          inLink: left >= link.left && right <= link.right,
        };
      }),
    );
    expect(labels.map((l) => l.text)).toEqual(['Today', 'Plan', 'Shop', 'Pantry', 'Home', 'Recipes']);
    for (const [i, label] of labels.entries()) {
      expect(label.lines, `${label.text} at ${size}`).toBe(1);
      expect(label.inLink, `${label.text} at ${size}`).toBe(true);
      expect(label.left, label.text!).toBeGreaterThanOrEqual(0);
      expect(label.right, label.text!).toBeLessThanOrEqual(320);
      if (i > 0) expect(label.left - labels[i - 1]!.right, `${label.text} at ${size}`).toBeGreaterThanOrEqual(2);
    }
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(sideways, size).toBeLessThanOrEqual(0);
  }
});

test('“Add to household” puts an item in its Home place, and Pantry’s Staples leave not-food ones to Household', async ({ page }) => {
  const { place, name } = await homeItem(page, false);
  const tag = stamp();
  const bleach = `Bleach ${tag}`;
  await call(page, 'POST', '/foods', { name: bleach, counted_as: 'count', not_food: true, staple: true });

  await page.goto('/household');
  await page.getByRole('button', { name: isPhone(page) ? 'Add to household' : '+ Add to household', exact: true }).click();
  const sheet = page.getByRole('dialog', { name: 'Add to household' });
  await sheet.getByRole('searchbox', { name: 'Find an ingredient' }).fill(name);
  await sheet.getByRole('button', { name, exact: true }).click();
  await expect(sheet.getByLabel(/^Where/)).toContainText(place);
  await expect(sheet.getByLabel(/^Where/).locator('option').first()).toHaveText(/^Bathroom /);
  await sheet.getByLabel('Amount').fill('3');
  await sheet.getByRole('button', { name: 'Add to household', exact: true }).click();
  await expect(sheet).toBeHidden();
  await expect(page.getByText(name, { exact: true })).toBeVisible();

  // The not-food staple is on Household's Staples, and not on Pantry's.
  await page.getByRole('group', { name: 'Filter' }).getByRole('button', { name: 'Staples' }).click();
  await expect(page.getByRole('button', { name: `Add ${bleach} to the shopping list` })).toBeVisible();
  await page.goto('/pantry');
  await expect(page.getByRole('heading', { name: 'Pantry', level: 1 })).toBeVisible();
  await expect(page.getByText(bleach)).toHaveCount(0);
});
