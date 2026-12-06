<script lang="ts">
  import '#lib/styles/fields.css';
  import Icon from './Icon.svelte';
  import { KEPT_BY, KEPT_BY_HINT } from '#lib/keptByWords.js';
  // "Pantry keeps it by" (newIngredient.svelte.ts): By weight · By volume · One by one ·
  // Don't count it, with the bundled table's guess first. Packet sizes can be added right
  // here, so they don't have to be added afterwards in the editor. A modal dialog:
  // Escape = Cancel.
  import { api, ApiError } from '#lib/api.js';
  import type { CountedAs } from '#lib/client/types.js';
  import { cantReachText, needsServer } from '#lib/downWords.js';
  import { network } from '#lib/network.svelte.js';
  import { newIngredient, type HowCounted, type NewSize } from '#lib/newIngredient.svelte.js';
  import { radioKeys } from '#lib/radioKeys.js';
  import { couldntAdd } from '#lib/errorWords.js';
  import Button from '#lib/components/Button.svelte';
  import ButtonRow from '#lib/components/ButtonRow.svelte';
  import Sheet from '#lib/components/Sheet.svelte';

  const uid = $props.id();

  const OPTIONS: { value: HowCounted; label: string; hint: string }[] = [
    { value: 'weight', label: 'By weight', hint: 'Grams and kilos: rice, flour, paneer' },
    { value: 'volume', label: 'By volume', hint: 'Millilitres and litres: milk, oil' },
    { value: 'count', label: 'One by one', hint: 'Whole things: onions, eggs, lemons' },
    {
      value: 'staple',
      label: 'Don’t count it',
      hint: 'Always assumed in stock: salt, kitchen roll, soap'
    }
  ];

  const pending = $derived(newIngredient.current);
  let name = $state('');
  let how = $state<HowCounted>('weight');
  /** The table's guess, when the table knew the name. */
  let guess = $state<HowCounted | null>(null);
  let guessed = $state<CountedAs>('weight');
  /** The person has picked one: a guess that arrives later doesn't change it. */
  let touched = false;
  let notFood = $state(false);
  let sizes = $state<NewSize[]>([]);
  let addingSize = $state(false);
  let sizeProblem = $state<string | null>(null);
  let problem = $state<string | null>(null);
  let busy = $state(false);

  const typed = $derived(name.trim());
  // Shopping only chooses (it queues the new ingredient), so it works with the server down;
  // the other callers make the ingredient on the server and say why Add is off (F130).
  const needsNetwork = $derived(pending?.mode !== 'choose' && network.offline);
  const offlineReason = $derived(needsServer(network.deviceOffline, cantReachText(true)));
  const ordered = $derived(
    guess
      ? [OPTIONS.find((o) => o.value === guess)!, ...OPTIONS.filter((o) => o.value !== guess)]
      : OPTIONS
  );
  const units = $derived(
    how === 'volume' ? ['ml', 'L'] : how === 'count' ? ['items'] : ['g', 'kg']
  );

  $effect(() => {
    if (pending) {
      name = pending.name;
      // A typed amount says how it is counted ("1 l" is by volume, F83); else By weight.
      how = pending.hint ?? 'weight';
      guess = null;
      guessed = pending.hint ?? 'weight';
      touched = pending.hint !== null;
      notFood = false;
      sizes = [];
      addingSize = false;
      sizeProblem = null;
      problem = null;
      busy = false;
    }
  });

  // The server's table is the guess; nothing is looked up on the internet. If the name is
  // changed in the box, ask again after a pause.
  $effect(() => {
    const asked = typed;
    if (!pending || !asked) return;
    const timer = setTimeout(() => {
      api<{ counted_as: CountedAs; from_table: boolean }>(
        'GET',
        `/foods/guess?name=${encodeURIComponent(asked)}`
      )
        .then((answer) => {
          if (asked !== typed) return;
          guessed = answer.counted_as;
          guess = answer.from_table ? answer.counted_as : null;
          if (!touched) how = answer.counted_as;
        })
        .catch(() => {});
    }, 150);
    return () => clearTimeout(timer);
  });

  let sizeName = $state('');
  let sizeAmount = $state('');
  let sizeUnit = $state('g');

  function startSize() {
    sizeName = '';
    sizeAmount = '';
    sizeUnit = units[0]!;
    addingSize = true;
  }

  function sizeKey(event: KeyboardEvent) {
    if (event.key !== 'Enter') return;
    event.preventDefault();
    addSize();
  }

  function addSize() {
    const label = sizeName.trim().toLowerCase();
    const amount = Number(sizeAmount.replace(',', '.'));
    const unit = how === 'count' ? 'count' : sizeUnit.toLowerCase();
    if (!label || !(amount > 0)) {
      sizeProblem = 'Give the size a name and an amount, like packet = 500 g.';
      return;
    }
    if (!/\p{L}/u.test(label)) {
      sizeProblem = 'Give the size a name, like tub or packet.';
      return;
    }
    sizeProblem = null;
    sizes = [...sizes, { name: label, amount, unit }];
    addingSize = false;
  }

  async function submit(event: SubmitEvent) {
    event.preventDefault();
    if (!typed || busy) return;
    if (pending?.mode === 'choose') {
      const staple = how === 'staple';
      newIngredient.pick({
        name: typed,
        staple,
        not_food: notFood,
        counted_as: staple ? guessed : (how as 'weight' | 'volume' | 'count'),
        sizes: staple ? [] : sizes
      });
      return;
    }
    busy = true;
    problem = null;
    try {
      await newIngredient.make(typed, how, sizes, notFood);
    } catch (error) {
      problem = error instanceof ApiError ? error.detail : couldntAdd('that ingredient');
      busy = false;
    }
  }

  function focusOnShow(node: HTMLElement) {
    node.focus();
  }
</script>

<!-- Says the code is here (a test waits for it; the sheet itself only exists while asking). -->
<span data-new-ingredient hidden></span>
{#if pending}
  <Sheet title={KEPT_BY} outside={false} onclose={() => newIngredient.cancel()}>
    <form onsubmit={submit}>
      {#if pending.name}
        <p class="name">{pending.name}</p>
      {:else}
        <label class="field">
          Name
          <input bind:value={name} placeholder="Tahini" use:focusOnShow />
        </label>
      {/if}

      <p class="kept-hint" id="{uid}-hint">{KEPT_BY_HINT}</p>
      <div
        class="options"
        role="radiogroup"
        aria-label={KEPT_BY}
        aria-describedby="{uid}-hint"
        use:radioKeys
      >
        {#each ordered as option (option.value)}
          <button
            type="button"
            role="radio"
            aria-checked={how === option.value}
            onclick={() => {
              touched = true;
              how = option.value;
            }}
          >
            <span class="label"
              >{option.label}{#if option.value === guess}<span class="guess">Our guess</span
                >{/if}</span
            >
            <span class="hint">{option.hint}</span>
          </button>
        {/each}
      </div>

      <!-- The tick and its hint are cabledrawer's words (spec 0.10.0; mockup Dark-NewItem10-Phone). -->
      {#if !pending?.forRecipe}
        <label class="tick">
          <input type="checkbox" bind:checked={notFood} aria-describedby="{uid}-not-food-hint" />
          <span class="box" aria-hidden="true"></span>
          <span class="tick-text">
            <span class="label">Not food</span>
            <span class="hint" id="{uid}-not-food-hint"
              >Kept out of recipes. It goes on the Household page when it’s in a Home place.</span
            >
          </span>
        </label>
      {/if}

      {#if how !== 'staple'}
        <section aria-labelledby="{uid}-sizes">
          <h3 id="{uid}-sizes">Packet sizes <span class="optional">(optional)</span></h3>
          {#if sizes.length}
            <ul class="sizes">
              {#each sizes as size, i (i)}
                <li>
                  <span
                    >{size.name} = {size.amount} {size.unit === 'count' ? 'items' : size.unit}</span
                  >
                  <button
                    type="button"
                    class="remove"
                    aria-label="Remove the {size.name} size"
                    onclick={() => (sizes = sizes.filter((_, j) => j !== i))}
                    ><Icon name="close" size={14} stroke={2.4} /></button
                  >
                </li>
              {/each}
            </ul>
          {/if}
          {#if addingSize}
            <div class="size-form" role="group" aria-label="Add a size">
              <label>
                Name
                <input
                  bind:value={sizeName}
                  placeholder="packet, tub, dozen…"
                  onkeydown={sizeKey}
                  use:focusOnShow
                />
              </label>
              <label>
                Amount
                <input
                  bind:value={sizeAmount}
                  inputmode="decimal"
                  maxlength="20"
                  placeholder="500"
                  onkeydown={sizeKey}
                />
              </label>
              {#if how !== 'count'}
                <label>
                  Unit
                  <select bind:value={sizeUnit}>
                    {#each units as unit (unit)}<option>{unit}</option>{/each}
                  </select>
                </label>
              {/if}
              <span class="size-buttons">
                <Button small onclick={addSize}>Add size</Button>
                <Button small quiet onclick={() => (addingSize = false)}>Cancel</Button>
              </span>
              {#if sizeProblem}<p class="mw-error" role="alert">{sizeProblem}</p>{/if}
            </div>
          {:else}
            <button type="button" class="link" onclick={startSize}>+ Add a size</button>
            <p class="hint">How it’s sold, like packet = 500 g, so lists can say “1 packet”.</p>
          {/if}
        </section>
      {/if}

      {#if problem}<p class="mw-error" role="alert">{problem}</p>{/if}
      <ButtonRow>
        <Button fill onclick={() => newIngredient.cancel()}>Cancel</Button>
        <Button
          type="submit"
          aria-describedby={needsNetwork ? `${uid}-down` : undefined}
          disabled={!typed || busy || needsNetwork}>Add</Button
        >
      </ButtonRow>
      {#if needsNetwork}<p class="hint down" id="{uid}-down">{offlineReason}</p>{/if}
    </form>
  </Sheet>
{/if}

<style>
  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-7);
  }

  h3 {
    font-size: var(--text-lg);
    font-weight: var(--weight-bold);
  }

  .optional,
  .hint {
    color: var(--color-text-muted);
    font-size: var(--text-md);
    font-weight: var(--weight-regular);
  }

  .name {
    margin-top: calc(-1 * var(--space-4));
    font-size: var(--text-xl);
    font-weight: var(--weight-bold);
  }

  .kept-hint {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .options {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .options button {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-height: var(--touch-target);
    padding: var(--space-5) var(--space-7);
    border: 1px solid var(--color-field-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    text-align: left;
    cursor: pointer;
  }

  .options button[aria-checked='true'] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-on-soft);
  }

  .options .label {
    font-size: var(--text-lg);
    font-weight: var(--weight-bold);
  }

  .options .hint {
    color: inherit;
  }

  .tick {
    position: relative;
    display: flex;
    align-items: center;
    gap: var(--space-6);
    min-height: var(--touch-target);
    padding: var(--space-4) var(--space-7);
    border: 1px solid var(--color-field-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    cursor: pointer;
  }

  /* The real checkbox covers the whole row (a 44 px target); a drawn box shows its state. */
  .tick input {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    min-height: 0;
    margin: 0;
    padding: 0;
    opacity: 0;
    cursor: pointer;
  }

  .tick .box {
    flex: none;
    display: grid;
    place-items: center;
    width: 1.25rem;
    height: 1.25rem;
    border: 2px solid var(--color-field-border);
    border-radius: 6px;
    background: var(--color-field);
    color: var(--color-inverse-text);
    font-size: var(--text-base);
    line-height: 1;
  }

  .tick input:checked + .box {
    border-color: var(--color-accent-hover);
    background: var(--color-accent-hover);
  }

  .tick input:checked + .box::after {
    content: '✓';
  }

  .tick input:focus-visible + .box {
    outline: var(--focus-width) solid var(--color-focus);
    outline-offset: 2px;
  }

  .tick-text {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .tick .label {
    font-size: var(--text-lg);
    font-weight: var(--weight-bold);
  }

  .guess {
    margin-left: var(--space-4);
    padding: 1px var(--space-4);
    border-radius: var(--radius-full);
    background: var(--color-surface);
    color: var(--color-accent-on-soft);
    font-size: var(--text-sm);
  }

  .field,
  .size-form label {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    color: var(--color-label);
    font-size: var(--text-md);
    font-weight: var(--weight-bold);
  }

  input,
  select {
    min-height: var(--touch-target);
    padding: 0 var(--space-6);
    border: 1px solid var(--color-field-border);
    border-radius: var(--radius-field);
    background: var(--color-field);
    color: var(--color-text);
    font: var(--weight-semibold) 1rem var(--font-ui);
  }

  .sizes {
    display: flex;
    flex-direction: column;
    margin: var(--space-3) 0;
    padding: 0;
    list-style: none;
  }

  .sizes li {
    display: flex;
    justify-content: space-between;
    align-items: center;
    min-height: var(--touch-target);
    border-bottom: 1px solid var(--color-divider);
    font-size: var(--text-lg);
    font-weight: var(--weight-semibold);
  }

  .size-form {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(7rem, 1fr));
    gap: var(--space-5);
    margin-top: var(--space-4);
  }

  .size-buttons {
    display: flex;
    grid-column: 1 / -1;
    gap: var(--space-4);
  }

  .link,
  .remove {
    min-height: var(--touch-target);
    padding: 0 var(--space-4);
    border: none;
    background: transparent;
    color: var(--color-accent);
    font: var(--weight-bold) var(--text-base) var(--font-ui);
    cursor: pointer;
  }

  .remove {
    min-width: var(--touch-target);
    color: var(--color-text-muted);
  }
</style>
