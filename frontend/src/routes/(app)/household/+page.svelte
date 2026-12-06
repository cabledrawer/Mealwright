<script lang="ts">
  // Household (mockups Dark-Household10-Desktop and -Phone, cabledrawer 5 Dec): laid out like
  // Pantry, with a card per Home place; its rows have the same amounts, running low and "+ List".
  // Like Pantry it needs the server. Chips: All · Running low · Staples. The same model as Pantry,
  // asked for the Home places (no Use soon, no tubs).
  import { browser } from '$app/env';
  import { addToPantry } from '#lib/addToPantry.svelte.js';
  import { untrack } from 'svelte';
  import Lazy from '#lib/components/Lazy.svelte';
  import FilterChips from '#lib/components/FilterChips.svelte';
  import EmptyState from '#lib/components/EmptyState.svelte';
  import Icon from '#lib/components/Icon.svelte';
  import Loading from '#lib/components/Loading.svelte';
  import OfflineNote from '#lib/components/OfflineNote.svelte';
  import PageHeader from '#lib/components/PageHeader.svelte';
  import PantryGroup from '#lib/components/PantryGroup.svelte';
  import type { PantryFilter } from '#lib/client/types.js';
  import { chipWords } from '#lib/restockWords.js';
  import { kitchen } from '#lib/freshness.svelte.js';
  import { householdLow } from '#lib/household.svelte.js';
  import { live } from '#lib/live.svelte.js';
  import { network } from '#lib/network.svelte.js';
  import { needsServer } from '#lib/downWords.js';
  import { toasts } from '#lib/toast.svelte.js';
  import { PantryModel } from '#lib/pantry.svelte.js';
  import { PantryList, listLabel } from '#lib/pantryList.svelte.js';
  import { plural } from '#lib/words.js';
  import { PHONE_QUERY } from '#lib/layout.js';

  const model = new PantryModel('home');
  const shopping = new PantryList();
  const uid = $props.id();

  let phone = $state(browser && matchMedia(PHONE_QUERY).matches);
  $effect(() => {
    const media = matchMedia(PHONE_QUERY);
    const onChange = () => (phone = media.matches);
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  });

  // Fetch again after any change, a new filter, or coming back to the tab.
  $effect(() => {
    void kitchen.version;
    void model.filter;
    void model.load();
  });
  $effect(() => {
    void kitchen.version;
    untrack(() => void shopping.refresh());
  });
  $effect(() => {
    const heard = live.shopping;
    untrack(() => {
      if (shopping.loaded && heard > shopping.cursor) void shopping.refresh();
    });
  });
  // Stock changed on another phone or window.
  let firstLive = true;
  $effect(() => {
    void live.pantry;
    if (firstLive) {
      firstLive = false;
      return;
    }
    void model.load();
  });
  // Needs the server: fetch again once it answers.
  let wasDown = false;
  $effect(() => {
    if (network.down) wasDown = true;
    else if (wasDown) {
      wasDown = false;
      void model.load();
      void shopping.refresh();
    }
  });

  const household = $derived(model.pantry);
  const places = $derived(household?.places ?? []);
  const low = $derived(household?.counts.running_low ?? 0);
  // The sidebar's number follows what this page was told.
  $effect(() => {
    if (household && model.filter === 'all') householdLow.count = low;
  });

  const FILTERS = $derived<{ value: PantryFilter; label: string }[]>([
    { value: 'all', label: 'All' },
    { value: 'running_low', label: low ? `Running low · ${low}` : 'Running low' },
    { value: 'staples', label: 'Staples' }
  ]);
  const summary = $derived(
    household
      ? `${places.length} ${plural(places.length, 'place', 'places')} · ${household.counts.items} ${plural(household.counts.items, 'item', 'items')}`
      : ''
  );
  const showPlaces = $derived(model.filter !== 'staples');
  const showStaples = $derived(model.filter !== 'running_low');
  const offlinePage = $derived(!household && network.down);

  /** "+ Add to household": the sheet online; offline, a toast says why it can't open, as on Pantry. */
  function addClicked() {
    if (network.offline) {
      toasts.show(
        needsServer(
          network.deviceOffline,
          'Adding to the household needs your Mealwright server. Try again when you’re back online.'
        )
      );
      return;
    }
    addToPantry.show();
  }
</script>

<svelte:document
  onvisibilitychange={() => document.visibilityState === 'visible' && void model.load()}
/>

{#snippet countLine()}
  {#if household}
    <span class="summary"
      >{summary + (low ? ' · ' : '')}{#if low}<span class="low">{low} running low</span>{/if}</span
    >
  {/if}
{/snippet}

<PageHeader
  title="Household"
  overline={phone || !household ? undefined : `${summary}${low ? ` · ${low} running low` : ''}`}
  count={phone ? countLine : undefined}
>
  {#snippet actions()}
    <!-- Nothing to add to while the page only says the server is needed, or there is no Home place. -->
    {#if offlinePage || (household && places.length === 0)}
      <!-- no button -->
    {:else if phone}
      <button type="button" class="add-round" aria-label="Add to household" onclick={addClicked}
        ><Icon name="plus" size={20} stroke={2.4} /></button
      >
    {:else}
      <button type="button" class="add-pill" aria-label="+ Add to household" onclick={addClicked}
        ><Icon name="plus" size={16} stroke={2.4} />Add to household</button
      >
    {/if}
  {/snippet}
</PageHeader>

{#if offlinePage}
  <OfflineNote screen="Household" />
{:else if model.problem && !household}
  <p class="problem" role="alert">
    {model.problem}
    <button type="button" class="link" onclick={() => void model.load()}>Try again</button>
  </p>
{:else if !household}
  <Loading />
{:else if places.length === 0}
  <EmptyState title="No Home places yet">Mark one in Settings, Shops &amp; places.</EmptyState>
{:else}
  <div class="page">
    <FilterChips
      label="Filter"
      options={FILTERS}
      selected={model.filter}
      onselect={(value) => (model.filter = value)}
    />
    {#if showPlaces}
      <section class="columns" aria-label="What’s in the household">
        {#each places as place (place.id)}
          <section class="card" aria-labelledby="{uid}-place-{place.id}">
            <div class="place-head">
              <h2 id="{uid}-place-{place.id}">{place.name}</h2>
              <span class="count">{place.items}</span>
            </div>
            {#if place.groups.length}
              <ul class="groups">
                {#each place.groups as group (group.food.id)}
                  <PantryGroup
                    {group}
                    {place}
                    {places}
                    {model}
                    {shopping}
                    swipes={false}
                    today={household.today}
                  />
                {/each}
              </ul>
            {:else}
              <p class="mw-quiet">Nothing in the {place.name}.</p>
            {/if}
          </section>
        {/each}
      </section>
    {/if}
    {#if showStaples && household.staples.length}
      <section class="staples" aria-labelledby="{uid}-staples">
        <h2 id="{uid}-staples">Staples</h2>
        <ul class="staple-chips">
          {#each household.staples as staple (staple.id)}
            {@const listed = shopping.onList(staple.id)}
            {@const restocked =
              staple.restocked_on && staple.restocked_days_ago != null
                ? chipWords(staple.restocked_on, staple.restocked_days_ago)
                : ''}
            <li>
              <button
                type="button"
                class="chip"
                class:listed
                aria-label={restocked
                  ? `${listLabel(staple.name, listed)}. ${restocked}`
                  : listLabel(staple.name, listed)}
                onclick={() => void shopping.tap({ ...staple, staple: true })}
              >
                <span class="chip-name"
                  >{staple.name}{#if listed}<Icon name="check" size={14} stroke={3} />{/if}</span
                >
                {#if restocked}<span class="restocked">{restocked}</span>{/if}
              </button>
            </li>
          {/each}
        </ul>
      </section>
    {/if}
  </div>
{/if}

{#if addToPantry.wanted}
  <Lazy
    load={() => import('#lib/components/AddToPantry.svelte')}
    onfail={() => addToPantry.fail()}
    {model}
    {places}
    today={household?.today ?? new Date().toISOString().slice(0, 10)}
    household
  />
{/if}

<style>
  .add-round {
    display: grid;
    place-items: center;
    padding: 0;
    width: var(--touch-target);
    height: var(--touch-target);
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-inverse);
    color: var(--color-inverse-text);
    cursor: pointer;
  }

  .add-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-height: var(--touch-target);
    padding: 0 18px;
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-inverse);
    color: var(--color-inverse-text);
    font-size: var(--text-base);
    font-weight: var(--weight-bold);
    cursor: pointer;
  }

  .page {
    display: flex;
    flex-direction: column;
    gap: var(--space-7);
    min-width: 0;
    container-type: inline-size;
  }

  .summary {
    color: var(--color-text-muted);
    font-size: var(--text-base);
    font-weight: var(--weight-medium);
  }

  .low {
    color: var(--color-use-soon-text);
    font-weight: var(--weight-bold);
  }

  /* A card per place: one column on the phone, two across, three when there's room. */
  .columns {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 14px;
    align-items: start;
  }

  @container (min-width: 600px) {
    .columns {
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @container (min-width: 900px) {
    .columns {
      grid-template-columns: repeat(3, minmax(0, 1fr));
    }
  }

  .card {
    padding: var(--space-6) var(--space-7);
    border-radius: var(--radius-2xl);
    background: var(--color-surface);
  }

  .place-head {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: baseline;
    gap: 0 var(--space-3);
    padding-bottom: var(--space-3);
  }

  .place-head h2 {
    min-width: 0;
    overflow-wrap: anywhere;
    font-size: var(--text-xl);
    font-weight: var(--weight-extrabold);
  }

  .count {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: var(--weight-semibold);
  }

  .groups {
    margin: 0;
    padding: 0;
  }

  .link {
    min-height: var(--touch-target);
    padding: 0;
    border: none;
    background: transparent;
    color: var(--color-accent);
    font-weight: var(--weight-bold);
    cursor: pointer;
  }

  .staples {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  .staples h2 {
    color: var(--color-text-muted);
    font-size: var(--text-md);
    font-weight: var(--weight-bold);
    letter-spacing: var(--tracking-overline);
    text-transform: uppercase;
  }

  .staple-chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .staple-chips .chip {
    display: inline-flex;
    flex-direction: column;
    align-items: flex-start;
    justify-content: center;
    min-height: var(--touch-target);
    padding: var(--space-2) var(--space-6);
    border: none;
    border-radius: var(--radius-full);
    background: var(--color-staple-chip);
    color: var(--color-text);
    font-size: var(--text-md);
    font-weight: var(--weight-semibold);
    cursor: pointer;
  }

  .chip-name {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .restocked {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: var(--weight-medium);
  }

  .staple-chips .chip.listed {
    background: var(--color-accent-soft);
    color: var(--color-accent-on-soft);
  }

  .staple-chips .chip.listed .restocked {
    color: var(--color-accent-on-soft);
  }
</style>
