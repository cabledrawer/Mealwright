import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import { addToPantry } from '#lib/addToPantry.svelte.js';
import { householdLow } from '#lib/household.svelte.js';
import { network } from '#lib/network.svelte.js';
import { session } from '#lib/session.svelte.js';
import { PLACES, toorDal } from '#lib/testing/fakeApi.js';
import { fakeShopping, ME, sampleCopy } from '#lib/testing/fakeShopping.js';
import { group, lot } from '#lib/testing/fakePantry.js';
import { dropPhone, freshPhone } from '#lib/testing/phone.js';
import { toasts } from '#lib/toast.svelte.js';
import { undoHistory } from '#lib/undo.svelte.js';
import Household from './+page.svelte';
import '#lib/styles/tokens.css';
import '#lib/styles/base.css';

// The Household page (0.10.0, mockups Dark-Household10-Desktop and -Phone): a card per Home place,
// the same rows as Pantry, chips All · Running low · Staples.

const bathroom = { id: 11, name: 'Bathroom', kind: 'cupboard' as const };
const sink = { id: 12, name: 'Under the sink', kind: 'cupboard' as const };

function sample(filter: 'all' | 'running_low' | 'staples' = 'all') {
  const toothpaste = group(71, 'Toothpaste', '1 tube', [lot('1 tube', null, null)], {
    running_low: true,
    place: bathroom
  });
  const soap = group(72, 'Soap', '3 bars', [lot('3 bars', null, null)], { place: bathroom });
  const tablets = group(73, 'Dishwasher tablets', '8 tablets', [lot('8 tablets', null, null)], {
    running_low: true,
    place: sink
  });
  const keep = (g: typeof soap) => filter === 'all' || (filter === 'running_low' && g.running_low);
  const groups = (list: (typeof soap)[]) => (filter === 'staples' ? [] : list.filter(keep));
  return {
    today: '2026-12-05',
    counts: { items: 3, tubs: 0, use_soon: 0, running_low: 2 },
    places: [
      {
        ...bathroom,
        items: groups([toothpaste, soap]).length,
        tubs: [],
        groups: groups([toothpaste, soap])
      },
      { ...sink, items: groups([tablets]).length, tubs: [], groups: groups([tablets]) }
    ],
    staples: [{ id: 80, name: 'Bleach' }]
  };
}

describe('the Household page', () => {
  const mounted: ReturnType<typeof mount>[] = [];
  let server: ReturnType<typeof fakeShopping>;

  async function render(width: number, answer: unknown = null) {
    server = fakeShopping(sampleCopy(), {
      'GET /pantry?area=home': [200, answer ?? sample()],
      'GET /pantry?filter=running_low&area=home': [200, sample('running_low')],
      'GET /pantry?filter=staples&area=home': [200, sample('staples')],
      'GET /places': [200, { places: PLACES }],
      'GET /shops': [200, { shops: [] }],
      'GET /foods/7': [200, toorDal()],
      'GET /foods?q=toor&limit=8': [
        200,
        {
          foods: [{ id: 7, name: 'Toor dal', other_names: [], matched_name: null, maybe_same: [] }],
          counts: {},
          total: 1,
          next: null
        }
      ]
    });
    await page.viewport(width, 1000);
    mounted.push(mount(Household, { target: document.body }));
    flushSync();
    await expect.element(page.getByRole('heading', { name: 'Household', level: 1 })).toBeVisible();
  }

  beforeEach(() => {
    freshPhone();
    session.me = { ...ME };
    undoHistory.clear();
    toasts.dismiss();
    householdLow.count = 0;
  });

  afterEach(async () => {
    addToPantry.close();
    await dropPhone();
    for (const component of mounted.splice(0)) unmount(component);
    document.body.innerHTML = '';
    vi.unstubAllGlobals();
    network.reset();
  });

  it('asks for the Home places, and shows a card per place with the header line', async () => {
    await render(1300);
    await expect.element(page.getByRole('heading', { name: 'Bathroom' })).toBeVisible();
    await expect.element(page.getByRole('heading', { name: 'Under the sink' })).toBeVisible();
    await expect.element(page.getByText('2 places · 3 items · 2 running low')).toBeVisible();
    await expect.element(page.getByText('Toothpaste', { exact: true })).toBeVisible();
    await expect.element(page.getByText('Soap', { exact: true })).toBeVisible();
    // It is the Home places only: nothing here is from the Kitchen.
    expect(page.getByRole('heading', { name: 'Fridge' }).elements()).toHaveLength(0);
    expect(server.requests.some((r) => r.path === '/pantry/use-soon')).toBe(false);
    // The sidebar's number follows the page.
    expect(householdLow.count).toBe(2);
  });

  it('has the chips All · Running low · 2 · Staples, and each one asks again', async () => {
    await render(1300);
    const filter = page.getByRole('group', { name: 'Filter' });
    await expect
      .element(filter.getByRole('button', { name: 'All' }))
      .toHaveAttribute('aria-pressed', 'true');
    await filter.getByRole('button', { name: 'Running low · 2' }).click();
    await vi.waitFor(() =>
      expect(page.getByText('Soap', { exact: true }).elements()).toHaveLength(0)
    );
    await expect.element(page.getByText('Toothpaste', { exact: true })).toBeVisible();
    await filter.getByRole('button', { name: 'Staples' }).click();
    await expect
      .element(page.getByRole('button', { name: 'Add Bleach to the shopping list' }))
      .toBeVisible();
    expect(page.getByRole('heading', { name: 'Bathroom' }).elements()).toHaveLength(0);
  });

  it('"+ List" on a running-low row adds it to the shopping list (phone too)', async () => {
    await render(390);
    await expect
      .element(page.getByText(/^2 places · 3 items/))
      .toHaveTextContent('2 places · 3 items · 2 running low');
    await vi.waitFor(() =>
      expect(server.requests.some((r) => r.path === '/shopping/sync')).toBe(true)
    );
    await page.getByRole('button', { name: 'Add Toothpaste to the shopping list' }).click();
    await vi.waitFor(() =>
      expect(server.actions.filter((a) => a.kind === 'add')).toMatchObject([
        { kind: 'add', list_id: 'main', food_id: 71 }
      ])
    );
    await vi.waitFor(() =>
      expect(toasts.current?.message).toBe('Toothpaste added to the shopping list')
    );
    expect(
      page.getByRole('button', { name: /^Add Soap to the shopping list/ }).elements()
    ).toHaveLength(0);
  });

  it('says so when there is no Home place yet', async () => {
    await render(1300, {
      today: '2026-12-05',
      counts: { items: 0, tubs: 0, use_soon: 0, running_low: 0 },
      places: [],
      staples: []
    });
    await expect.element(page.getByText('No Home places yet')).toBeVisible();
    // Cabledrawer 5 Dec: the title and the line, with exactly these words; no add button.
    expect(document.querySelector('.empty')?.textContent?.replace(/\s+/g, ' ').trim()).toBe(
      'No Home places yet Mark one in Settings, Shops & places.'
    );
    expect(page.getByRole('button', { name: /Add to household/ }).elements()).toHaveLength(0);
  });

  it('computer: "+ Add to household" opens the add sheet, titled Add to household', async () => {
    await render(1300);
    const button = page.getByRole('button', { name: '+ Add to household', exact: true });
    expect(button.element().textContent?.trim()).toBe('Add to household');
    expect(button.element().querySelector('svg')).not.toBeNull();
    await button.click();
    await expect.element(page.getByRole('dialog', { name: 'Add to household' })).toBeVisible();
    expect(page.getByRole('dialog', { name: 'Add to pantry' }).elements()).toHaveLength(0);
    expect(toasts.current).toBeNull();
  });

  it('phone: the round + is named Add to household', async () => {
    await render(390);
    const button = page.getByRole('button', { name: 'Add to household', exact: true });
    expect(button.element().textContent?.trim()).toBe('');
    await button.click();
    await expect.element(page.getByRole('dialog', { name: 'Add to household' })).toBeVisible();
  });

  it('the add sheet lists the Home places first', async () => {
    await render(1300);
    await page.getByRole('button', { name: '+ Add to household', exact: true }).click();
    const sheet = page.getByRole('dialog', { name: 'Add to household' });
    await sheet.getByRole('searchbox', { name: 'Find an ingredient' }).fill('toor');
    await sheet.getByRole('button', { name: 'Toor dal' }).click();
    await expect.element(sheet.getByLabelText(/^Where/)).toBeVisible();
    const options = [...document.querySelectorAll('select.where option')].map((o) =>
      o.textContent?.trim()
    );
    expect(options.slice(0, 2)).toEqual(['Bathroom', 'Under the sink']);
    // The button on the sheet carries the same title.
    await expect.element(sheet.getByRole('button', { name: 'Add to household' })).toBeVisible();
  });
});
