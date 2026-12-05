import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it } from 'vitest';
import { page } from 'vitest/browser';
import TabBar from './TabBar.svelte';
import '../styles/tokens.css';
import '../styles/base.css';

// Six bottom tabs from 0.10.0: Home (Household) sits after Pantry (cabledrawer 5 Dec).
describe('the bottom tabs', () => {
  let component: ReturnType<typeof mount> | null = null;

  afterEach(() => {
    if (component) unmount(component);
    component = null;
    document.body.innerHTML = '';
  });

  it('are Today · Plan · Shop · Pantry · Home · Recipes, and Home opens Household', async () => {
    await page.viewport(390, 800);
    component = mount(TabBar, { target: document.body });
    flushSync();
    const tabs = page.getByRole('navigation', { name: 'Main' }).getByRole('link');
    await expect.element(tabs.first()).toBeVisible();
    expect(tabs.elements().map((tab) => tab.textContent?.trim())).toEqual([
      'Today',
      'Plan',
      'Shop',
      'Pantry',
      'Home',
      'Recipes'
    ]);
    await expect
      .element(page.getByRole('link', { name: 'Home', exact: true }))
      .toHaveAttribute('href', '/household');
  });

  // The labels must not overlap or wrap at 320 px wide, nor with larger text.
  it('keep each label on one line at 320 px wide and at 200% text', async () => {
    await page.viewport(320, 700);
    document.documentElement.style.fontSize = '32px';
    try {
      component = mount(TabBar, { target: document.body });
      flushSync();
      const labels = [...document.querySelectorAll<HTMLElement>('.tabbar a span')];
      expect(labels).toHaveLength(6);
      const boxes = labels.map((label) => label.getBoundingClientRect());
      for (const [i, box] of boxes.entries()) {
        expect(box.height, labels[i]!.textContent ?? '').toBeLessThan(
          parseFloat(getComputedStyle(labels[i]!).lineHeight || '0') * 1.5 || 100
        );
        if (i > 0) expect(box.left).toBeGreaterThanOrEqual(boxes[i - 1]!.right);
      }
    } finally {
      document.documentElement.style.fontSize = '';
    }
  });
});
