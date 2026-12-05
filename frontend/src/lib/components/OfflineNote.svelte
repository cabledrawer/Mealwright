<script lang="ts">
  // What an online-only screen shows while the server can't be reached (spec section 6,
  // "Opening the app offline", cabledrawer 18 Oct). Pantry, Ingredients and Settings need the
  // server in 0.3; the shopping list works from the phone's copy, so point there. The words
  // say why: no network on this device, or no answer from the server (cabledrawer 30 Oct).
  import { resolve } from '$app/paths';
  import { downBody, downTitle } from '#lib/downWords.js';
  import { network } from '#lib/network.svelte.js';
  import type { ItemLabel } from '../../routes/(app)/settings/items.js';

  let {
    screen
  }: {
    screen:
      | 'Pantry'
      | 'Household'
      | 'Ingredients'
      | 'Recipes'
      | 'Drafts'
      | 'Settings'
      | 'Plan'
      | 'Today'
      // A Settings page: its own name, from settings/items.ts (FE1).
      | ItemLabel;
  } = $props();
</script>

<section class="offline" aria-labelledby="offline-note-title">
  <h2 id="offline-note-title">{downTitle(network.deviceOffline)}</h2>
  <p>{downBody(screen, network.deviceOffline)}</p>
  <a class="shopping" href={resolve('/(app)/shopping')}>Shopping</a>
</section>

<style>
  .offline {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-4);
    max-width: 860px;
    padding: var(--space-8);
    border-radius: var(--radius-3xl);
    background: var(--color-surface);
  }

  h2 {
    font-size: var(--text-3xl);
    font-weight: var(--weight-extrabold);
  }

  p {
    color: var(--color-text-muted);
    font-size: var(--text-base);
    line-height: 1.5;
  }

  .shopping {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 54px;
    padding: 0 var(--space-8);
    border-radius: var(--radius-button);
    background: var(--color-inverse);
    color: var(--color-inverse-text);
    font-size: 1rem;
    font-weight: var(--weight-bold);
    text-decoration: none;
  }

  @media (min-width: 768px) {
    .offline {
      padding: 28px;
    }
  }
</style>
