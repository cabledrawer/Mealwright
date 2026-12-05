import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { page, userEvent } from 'vitest/browser';
import { SERVER_DOWN_TRY_LATER } from '#lib/downWords.js';
import { network } from '#lib/network.svelte.js';
import { newIngredient } from '#lib/newIngredient.svelte.js';
import NewIngredient from './NewIngredient.svelte';
import '../styles/tokens.css';
import '../styles/base.css';

// F130: Shopping only chooses, so it works with the server down; the callers that make the
// ingredient on the server keep Add off and say why.
describe('"Pantry keeps it by" with the server down', () => {
  let component: ReturnType<typeof mount> | null = null;

  beforeEach(() => {
    // The server is really down: the sheet's "how is it counted?" guess fails too. Left to
    // reach the test server, its answer would mark the network as back and enable Add.
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')));
    network.offline = true;
    network.deviceOffline = false;
    component = mount(NewIngredient, { target: document.body });
    flushSync();
  });

  afterEach(() => {
    newIngredient.cancel();
    if (component) unmount(component);
    network.offline = false;
    network.deviceOffline = false;
    vi.unstubAllGlobals();
  });

  it('choose mode (Shopping): Add works and hands the choice back', async () => {
    const answer = newIngredient.choose('Curry leaves');
    await expect.element(page.getByRole('button', { name: 'Add', exact: true })).toBeEnabled();
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    expect(await answer).toMatchObject({ name: 'Curry leaves', counted_as: 'weight' });
  });

  it('ask mode (makes it on the server): Add is off and says why under the button', async () => {
    void newIngredient.ask('Curry leaves');
    await expect.element(page.getByRole('button', { name: 'Add', exact: true })).toBeDisabled();
    await expect.element(page.getByText(SERVER_DOWN_TRY_LATER)).toBeVisible();
  });

  it('Escape cancels the question and a tap outside does nothing', async () => {
    const answer = newIngredient.choose('Curry leaves');
    const dialog = page.getByRole('dialog', { name: 'Pantry keeps it by' });
    await expect.element(dialog).toBeVisible();
    const box = document.querySelector('dialog')!;
    box.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    await expect.element(dialog).toBeVisible();
    await userEvent.keyboard('{Escape}');
    expect(await answer).toBeNull();
  });
});

// 0.10.0 (cabledrawer 5 Dec): the Not food tick under the counting choices.
describe('the Not food tick', () => {
  let component: ReturnType<typeof mount> | null = null;
  let bodies: unknown[];

  beforeEach(() => {
    bodies = [];
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
      if (init?.method === 'POST') {
        bodies.push(JSON.parse(String(init.body)));
        return Promise.resolve(
          new Response(
            JSON.stringify({
              food: { id: 5, name: 'Toothpaste', counted_as: 'count', staple: false },
              change: null
            }),
            { status: 201, headers: { 'content-type': 'application/json' } }
          )
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify({ counted_as: 'weight', from_table: false }), {
          headers: { 'content-type': 'application/json' }
        })
      );
    });
    component = mount(NewIngredient, { target: document.body });
    flushSync();
  });

  afterEach(() => {
    newIngredient.cancel();
    if (component) unmount(component);
    vi.unstubAllGlobals();
  });

  it('starts unticked, says what it does, and hands back not_food when ticked', async () => {
    const answer = newIngredient.choose('Toothpaste');
    const tick = page.getByRole('checkbox', { name: /Not food/ });
    await expect.element(tick).not.toBeChecked();
    await tick.click();
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    expect(await answer).toMatchObject({ name: 'Toothpaste', not_food: true });
  });

  it('an unticked answer says not_food is false', async () => {
    const answer = newIngredient.choose('Toothpaste');
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    expect(await answer).toMatchObject({ not_food: false });
  });

  it('making it online sends not_food only when ticked', async () => {
    void newIngredient.ask('Toothpaste');
    await page.getByRole('checkbox', { name: /Not food/ }).click();
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ name: 'Toothpaste', not_food: true });

    void newIngredient.ask('Rice');
    await page.getByRole('button', { name: 'Add', exact: true }).click();
    await vi.waitFor(() => expect(bodies).toHaveLength(2));
    expect(bodies[1]).not.toHaveProperty('not_food');
  });

  it('has no tick when the item is made for a recipe line: it is food', async () => {
    void newIngredient.ask('Rice', true);
    const add = page.getByRole('button', { name: 'Add', exact: true });
    await expect.element(add).toBeVisible();
    expect(document.querySelector('.tick')).toBeNull();
    await add.click();
    await vi.waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).not.toHaveProperty('not_food');
  });
});
