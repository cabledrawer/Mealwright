<script lang="ts">
  // Desktop only (mockup ShopRows-Desktop): "Put away", beside the list. Ticked items with an
  // amount go straight into the pantry, and every ticked row says where it went; here you can
  // also choose where the last one went, or Undo last tick. The phone has the toast
  // ("Coriander → Fridge · Change · Undo") instead.
  import { standingTicks } from '#lib/shopping/view.js';
  import type { ListItem } from '#lib/shopping/types.js';
  import type { ShoppingModel } from '#lib/shopping/store.svelte.js';
  import NewPlace, { NEW_PLACE } from '../NewPlace.svelte';

  let { model }: { model: ShoppingModel } = $props();
  const uid = $props.id();
  let addingPlace = $state(false);
  /** The row the "+ Place" box was opened for: the place goes to it, whatever is ticked or
   * undone while the server answers (L3). */
  let addingFor: ListItem | null = null;
  /** That row is a not-food item: its new place starts as Home (0.10.0). */
  let addingNotFood = $state(false);

  const last = $derived(model.lastTicked);
  const item = $derived(last ? model.item(last.itemId) : undefined);
  // The row itself is rebuilt on every live update (a new object, the same id): only another
  // row closes the box, so a live update doesn't (M2).
  const itemId = $derived(item?.id);
  $effect(() => {
    void itemId;
    addingPlace = false;
  });
  const standing = $derived(item?.ticks.some((t) => t.standing) ?? false);
  // Offline the tick has no place yet: where it will go (its usual place) shows meanwhile.
  const placeId = $derived(item ? model.placeOf(item, last?.tickId) : null);

  /** The same Undo as the toast's, so "Undone: …" shows here too. */
  function undo() {
    return model.undoLastTick();
  }
</script>

<section class="panel" aria-labelledby="{uid}-t">
  <h2 id="{uid}-t">Put away</h2>
  <p class="hint">
    Ticked items with an amount go straight into the pantry. Each ticked row says where it went.
  </p>
  {#if last && item && standing}
    <div class="row">
      <span class="what">{last.name}{item.display ? `, ${item.display}` : ''}</span>
      {#if placeId !== null && model.putAwayFor(item).kind === 'amount'}
        <label>
          Where
          <select
            value={placeId}
            onchange={(event) => {
              if (event.currentTarget.value === NEW_PLACE) {
                addingFor = item;
                addingNotFood = model.food(item.food_id)?.not_food ?? false;
                addingPlace = true;
                event.currentTarget.value = String(placeId);
              } else void model.putAway(item, Number(event.currentTarget.value));
            }}
          >
            {#each model.placeChoices as place (place.id)}
              <option value={place.id}>{place.name}</option>
            {/each}
            <option value={NEW_PLACE}>+ Place</option>
          </select>
        </label>
      {/if}
    </div>
    {#if addingPlace && placeId !== null}
      <NewPlace
        notFood={addingNotFood}
        onadded={(added) => {
          addingPlace = false;
          // Still ticked: put it there. Undone or removed meanwhile: the place is made, no more.
          const row = addingFor && model.item(addingFor.id);
          if (row && standingTicks(row).length) void model.putAway(row, added.id);
        }}
        oncancel={() => (addingPlace = false)}
      />
    {/if}
    <button type="button" class="link" onclick={() => void undo()}>Undo last tick</button>
  {/if}
</section>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    padding: var(--space-7) 18px;
    border-radius: var(--radius-2xl);
    background: var(--color-surface);
  }

  h2 {
    font-size: 1rem;
    font-weight: var(--weight-extrabold);
  }

  .hint {
    color: var(--color-text-muted);
    font-size: var(--text-md);
  }

  .row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-4);
    min-height: 44px;
    border-top: 1px solid var(--color-divider);
  }

  .what {
    font-size: var(--text-base);
    font-weight: var(--weight-semibold);
  }

  label {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-md);
  }

  select {
    min-height: var(--touch-target);
    padding: 0 var(--space-4);
    border: 1px solid var(--color-field-border);
    border-radius: var(--radius-md);
    background: var(--color-field);
    color: var(--color-text);
    font: var(--weight-semibold) 1rem var(--font-ui);
  }

  .link {
    align-self: flex-start;
    min-height: var(--touch-target);
    padding: 0;
    border: none;
    background: transparent;
    color: var(--color-accent);
    font: var(--weight-bold) var(--text-base) var(--font-ui);
    cursor: pointer;
  }
</style>
