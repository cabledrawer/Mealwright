import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { page } from 'vitest/browser';
import '#lib/styles/tokens.css';
import '#lib/styles/base.css';
import { network } from '#lib/network.svelte.js';
import { placesAndShops } from '#lib/placesAndShops.svelte.js';
import { fakeApi } from '#lib/testing/fakeApi.js';
import ShopsPlaces from './ShopsPlaces.svelte';

// Settings › Shops & places: the Kitchen / Home switch on every place (0.10.0).
const PLACES = [
  { id: 1, name: 'Fridge', kind: 'fridge', area: 'kitchen', things: 8 },
  { id: 2, name: 'Freezer', kind: 'freezer', area: 'kitchen', things: 1 },
  { id: 5, name: 'Bathroom', kind: 'cupboard', area: 'home', things: 0 }
];

describe('Shops & places: Kitchen or Home', () => {
  let component: ReturnType<typeof mount> | null = null;

  beforeEach(() => {
    network.offline = false;
    placesAndShops.forget();
  });

  afterEach(() => {
    if (component) unmount(component);
    component = null;
    network.offline = false;
    vi.unstubAllGlobals();
  });

  function show(routes: Parameters<typeof fakeApi>[0] = {}) {
    const requests = fakeApi({
      'GET /places': [200, { places: PLACES }],
      'GET /shops': [200, { shops: [] }],
      ...routes
    });
    component = mount(ShopsPlaces, { target: document.body });
    flushSync();
    return requests;
  }

  it('has a Kitchen / Home switch on every place, showing the one it is in', async () => {
    show();
    const fridge = page.getByRole('radiogroup', { name: 'Fridge shows on' });
    await expect.element(fridge.getByRole('radio', { name: 'Kitchen' })).toBeChecked();
    await expect.element(fridge.getByRole('radio', { name: 'Home' })).not.toBeChecked();
    const bathroom = page.getByRole('radiogroup', { name: 'Bathroom shows on' });
    await expect.element(bathroom.getByRole('radio', { name: 'Home' })).toBeChecked();
    await expect.element(page.getByRole('radiogroup', { name: 'Freezer shows on' })).toBeVisible();
  });

  it('says how many things are kept in each place, as the mockup does', async () => {
    show();
    await expect.element(page.getByText('8 things', { exact: true })).toBeVisible();
    await expect.element(page.getByText('1 thing', { exact: true })).toBeVisible();
    await expect.element(page.getByText('0 things', { exact: true })).toBeVisible();
  });

  it('a place added here says 0 things straight away', async () => {
    show({
      'GET /places': [200, { places: PLACES.slice(0, 2) }],
      'POST /places': [201, { id: 9, name: 'Garage', kind: 'cupboard', area: 'kitchen' }]
    });
    await page.getByRole('button', { name: '+ New place' }).click();
    await page.getByRole('textbox', { name: 'New place' }).fill('Garage');
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    await expect.element(page.getByText('Garage', { exact: true })).toBeVisible();
    await expect.element(page.getByText('0 things', { exact: true })).toBeVisible();
  });

  it('keeps the count after a rename', async () => {
    show({
      'PATCH /places/1': [200, { id: 1, name: 'Big fridge', kind: 'fridge', area: 'kitchen' }]
    });
    await page.getByRole('button', { name: 'Rename Fridge' }).click();
    const box = page.getByRole('textbox', { name: 'Name of Fridge' });
    await box.fill('Big fridge');
    await page.getByRole('button', { name: 'Save', exact: true }).click();
    await expect.element(page.getByText('Big fridge', { exact: true })).toBeVisible();
    await expect.element(page.getByText('8 things', { exact: true })).toBeVisible();
  });

  it('switching a place to Home sends only its area and shows it at once', async () => {
    const requests = show({
      'PATCH /places/1': [200, { id: 1, name: 'Fridge', kind: 'fridge', area: 'home' }]
    });
    const fridge = page.getByRole('radiogroup', { name: 'Fridge shows on' });
    await fridge.getByRole('radio', { name: 'Home' }).click();
    await expect.element(fridge.getByRole('radio', { name: 'Home' })).toBeChecked();
    await vi.waitFor(() => {
      const patch = requests.find((r) => r.method === 'PATCH');
      expect(patch?.path).toBe('/places/1');
      expect(patch?.body).toEqual({ area: 'home' });
    });
  });

  it('puts it back when the server refuses', async () => {
    show({ 'PATCH /places/5': [500, { detail: 'No' }] });
    const bathroom = page.getByRole('radiogroup', { name: 'Bathroom shows on' });
    await bathroom.getByRole('radio', { name: 'Kitchen' }).click();
    await expect.element(bathroom.getByRole('radio', { name: 'Home' })).toBeChecked();
  });

  it('sends nothing when the chosen one is tapped again', async () => {
    const requests = show();
    await page
      .getByRole('radiogroup', { name: 'Fridge shows on' })
      .getByRole('radio', { name: 'Kitchen' })
      .click();
    expect(requests.some((r) => r.method === 'PATCH')).toBe(false);
  });
});
