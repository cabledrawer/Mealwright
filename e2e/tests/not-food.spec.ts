import { test, expect, type Page } from './clock.ts';
import { checkPage, isPhone, setAccountTheme } from './a11y.ts';

// Not food in use (0.10), against the real server. Runs in the "phone 0.10 not food" and
// "desktop 0.10 not food" projects, signed in as the test admin.

const unique = (name: string) =>
  `${name} ${test.info().project.name.replace(/\D/g, '')}${Date.now() % 100000}`;

test.beforeEach(async ({ page }) => {
  await setAccountTheme(page, 'auto');
});

/** Make a not-food item the way a person does: search a new name, tick Not food, Add. */
async function makeNotFoodItem(page: Page, name: string) {
  await page.goto('/recipes/ingredients');
  await page.getByRole('searchbox', { name: 'Search ingredients' }).fill(name);
  await page
    .getByRole('region', { name: 'All ingredients' })
    .getByRole('button', { name: `+ New ingredient: “${name}”` })
    .click();
  const question = page.getByRole('dialog', { name: 'Pantry keeps it by' });
  await question.getByRole('radio', { name: /By weight/ }).click();
  await question.getByRole('checkbox', { name: /Not food/ }).check();
  await question.getByRole('button', { name: 'Add', exact: true }).click();
}

test('a new item ticked Not food is an item: its editor says Item, and it is kept out of recipes', async ({
  page,
}) => {
  const name = unique('Kitchen roll');
  await makeNotFoodItem(page, name);

  // Its editor opens, labelled by its name as food's is (phone: the sheet; computer: the side panel).
  const editor = isPhone(page)
    ? page.getByRole('dialog', { name: `Edit ${name}` })
    : page.getByRole('complementary', { name: `Edit ${name}` });
  await expect(editor).toBeVisible();
  await expect(editor.getByRole('switch', { name: 'Not food', exact: true })).toHaveAttribute(
    'aria-checked',
    'true',
  );

  // A recipe's ingredient picker never offers it.
  const made = await page.request.post('/api/v1/recipes', {
    data: { name: unique('Not food picker') },
    headers: { 'idempotency-key': crypto.randomUUID() },
  });
  expect(made.status(), await made.text()).toBeLessThan(300);
  const recipe = (await made.json()) as { id: number };
  await page.goto(`/recipes/${recipe.id}/edit`);
  await page.getByRole('button', { name: '+ Add line' }).first().click();
  const box = page.getByLabel('Ingredient 1', { exact: true });
  await box.fill(name);
  const list = page.getByRole('listbox', { name: 'Matching ingredients' });
  await expect(list.getByRole('option', { name: /^\+ New ingredient/ })).toBeVisible();
  await expect(list.getByRole('option', { name: new RegExp(`^${name}`) })).toHaveCount(0);
});

test('the filter reads All, Food and Not food, opens on All, and tags not-food rows', async ({
  page,
}) => {
  const name = unique('Dish soap');
  await makeNotFoodItem(page, name);
  await page.goto('/recipes/ingredients');
  const show = page.getByRole('group', { name: 'Show only' });
  await expect(show.getByRole('button')).toHaveText(['All', 'Food', 'Not food']);
  await expect(show.getByRole('button', { name: 'All', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByText(/ingredients? · \d+ not food/)).toBeVisible();

  const list = page.getByRole('region', { name: 'All ingredients' });
  const search = page.getByRole('searchbox', { name: 'Search ingredients' });
  await search.fill(name);
  const row = list.getByRole('button', { name: new RegExp(`^${name}`) });
  await expect(row).toContainText('Not food');

  await show.getByRole('button', { name: 'Food', exact: true }).click();
  await expect(show.getByRole('button', { name: 'Food', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(row).toHaveCount(0);

  await show.getByRole('button', { name: 'Not food', exact: true }).click();
  await expect(row).toBeVisible();
  // Under the filter every row is not food, so the tag is left off.
  await expect(row).not.toContainText('Not food');
  await checkPage(page);

  // The editor of a not-food row says Item.
  await row.click();
  await expect(
    isPhone(page)
      ? page.getByRole('dialog', { name: `Edit ${name}` })
      : page.getByRole('complementary', { name: `Edit ${name}` }),
  ).toBeVisible();
});
