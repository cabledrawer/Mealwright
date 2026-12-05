import { test, expect, type Page } from './clock.ts';
import { checkPage, isPhone, setAccountTheme } from './a11y.ts';
import { call, stamp } from './helpers.ts';

// Places: Kitchen or Home (0.10), against the real server. Runs in the "phone 0.10 places" and
// "desktop 0.10 places" projects, signed in as the test admin.

test.beforeEach(async ({ page }) => {
  await setAccountTheme(page, 'auto');
});

type Json = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

const placesOf = async (page: Page) => ((await (await page.request.get('/api/v1/places')).json()).places as Json[]);

/** In the pantry's own answer: is this ingredient on a Pantry card? */
async function onPantry(page: Page, name: string) {
  const pantry = (await (await page.request.get('/api/v1/pantry')).json()) as Json;
  return pantry.places.some((p: Json) => p.groups.some((g: Json) => g.food.name === name));
}

test('switching a place to Home in Settings takes its rows off Pantry, and back again', async ({ page }) => {
  const tag = stamp();
  const place = `Shelf ${tag}`;
  const name = `Rice ${tag}`;
  const made = await call(page, 'POST', '/places', { name: place, kind: 'cupboard' });
  const food = (await call(page, 'POST', '/foods', { name, counted_as: 'weight', place_id: made.id })).food;
  await call(page, 'POST', '/stock', { food_id: food.id, amount: { amount: 300, unit: 'g' }, place_id: made.id });
  expect(await onPantry(page, name)).toBe(true);

  await page.goto('/settings/shops-places');
  const places = page.getByRole('region', { name: 'Places at home', exact: true });
  const row = places.getByRole('listitem').filter({ hasText: place });
  const shows = row.getByRole('radiogroup', { name: `${place} shows on` });
  await expect(shows.getByRole('radio', { name: 'Kitchen' })).toBeChecked();
  await checkPage(page);

  await shows.getByRole('radio', { name: 'Home' }).click();
  await expect(shows.getByRole('radio', { name: 'Home' })).toBeChecked();
  await expect.poll(async () => (await placesOf(page)).find((p) => p.name === place)?.area).toBe('home');
  await expect.poll(() => onPantry(page, name)).toBe(false);

  // The Pantry screen no longer shows it, and a reload keeps the choice.
  await page.goto('/pantry');
  await page
    .getByRole('searchbox', { name: isPhone(page) ? 'Search pantry' : 'Find in pantry' })
    .fill(name);
  await expect(page.getByText(name)).toHaveCount(0);
  await page.goto('/settings/shops-places');
  await expect(
    page
      .getByRole('radiogroup', { name: `${place} shows on` })
      .getByRole('radio', { name: 'Home' }),
  ).toBeChecked();

  // Nothing was lost: switching back brings the row back.
  await page
    .getByRole('radiogroup', { name: `${place} shows on` })
    .getByRole('radio', { name: 'Kitchen' })
    .click();
  await expect.poll(() => onPantry(page, name)).toBe(true);
});

test('“+ Place” from a not-food item makes a Home place', async ({ page }) => {
  const tag = stamp();
  const name = `Soap ${tag}`;
  const where = `Bathroom ${tag}`;
  await call(page, 'POST', '/foods', { name, counted_as: 'weight', not_food: true });

  await page.goto('/recipes/ingredients');
  await page.getByRole('searchbox', { name: 'Search ingredients' }).fill(name);
  await page
    .getByRole('region', { name: 'All ingredients' })
    .getByRole('button', { name: new RegExp(`^${name}`) })
    .click();
  const editor = isPhone(page)
    ? page.getByRole('dialog', { name: `Edit ${name}` })
    : page.getByRole('complementary', { name: `Edit ${name}` });
  await editor.getByLabel(/^Lives in/).selectOption({ label: '+ Place' });
  const box = page.getByRole('group', { name: 'New place' });
  await box.getByRole('textbox', { name: 'Place’s name' }).fill(where);
  await box.getByRole('button', { name: 'Add place' }).click();
  await expect.poll(async () => (await placesOf(page)).find((p) => p.name === where)?.area).toBe('home');

  // Any other start makes a Kitchen place.
  const shelf = `Shelf ${tag}`;
  await call(page, 'POST', '/foods', { name: `Lentils ${tag}`, counted_as: 'weight' });
  await page.goto('/recipes/ingredients');
  await page.getByRole('searchbox', { name: 'Search ingredients' }).fill(`Lentils ${tag}`);
  await page
    .getByRole('region', { name: 'All ingredients' })
    .getByRole('button', { name: new RegExp(`^Lentils ${tag}`) })
    .click();
  const food = isPhone(page)
    ? page.getByRole('dialog', { name: `Edit Lentils ${tag}` })
    : page.getByRole('complementary', { name: `Edit Lentils ${tag}` });
  await food.getByLabel(/^Lives in/).selectOption({ label: '+ Place' });
  const second = page.getByRole('group', { name: 'New place' });
  await second.getByRole('textbox', { name: 'Place’s name' }).fill(shelf);
  await second.getByRole('button', { name: 'Add place' }).click();
  await expect.poll(async () => (await placesOf(page)).find((p) => p.name === shelf)?.area).toBe('kitchen');
});
