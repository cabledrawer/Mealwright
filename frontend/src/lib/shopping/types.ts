import type { PackSuggestion } from '#lib/client/types.js';
import type { PackChoice } from '#lib/client/foods.js';

// The shopping copy the screen draws from. Its shape is the "changes since" answer of
// docs/dev/sync-protocol.md section 5.5, so the offline copy (PR 6) can fill it directly.

export interface Person {
  login_id: number;
  name: string;
}

export interface Tick {
  id: string;
  by: Person;
  at: string;
  place_id: number | null;
  bought: { amount: number; display: string } | null;
  standing: boolean;
  /** "Already have it": found at home, not bought. */
  found?: boolean;
}

export interface ListRow {
  id: string;
  name: string;
  main: boolean;
  position: number;
  removed: boolean;
}

export interface ListItem {
  id: string;
  list_id: string;
  food_id: number;
  shop_id: number | null;
  /** In the ingredient's base unit (g, ml or items); null when left blank. */
  amount: number | null;
  size_id: number | null;
  /** The server's as-sold wording ("1 bunch"). */
  display: string | null;
  /** Whole packs to buy and, with no Usual size, the common sizes to pick (F120). */
  pack?: {
    packs?: number | null;
    suggestions: PackSuggestion[];
    alternative?: PackChoice | null;
  } | null;
  source: string;
  hand_edited: boolean;
  put_away_place_id: number | null;
  ticks: Tick[];
  added_by: Person | null;
  deleted: boolean;
  merged_into_id: string | null;
}

export interface Note {
  id: number;
  list_id: string;
  item_id: string | null;
  food_id: number | null;
  text: string;
  undo: string | null;
  gone: boolean;
}

export interface Question {
  id: number;
  list_id: string;
  item_id: string;
  title: string;
  text: string;
  yes: string;
  no: string;
  open: boolean;
}

export interface FoodSize {
  id: number;
  name: string;
  plural: string;
  /** Base amount of one (500 for a 500 g packet). */
  amount: number;
  usual: boolean;
}

export interface ShopFood {
  id: number;
  name: string;
  other_names: string[];
  counted_as: 'weight' | 'volume' | 'count';
  staple: boolean;
  /** 0.10.0: switched on for things that are not food (an older server leaves it out). */
  not_food?: boolean;
  aisle: string;
  shop_id: number | null;
  place_id: number | null;
  count_word?: string | null;
  count_word_plural?: string | null;
  /** Not sent by "changes since" (the copy has no such field): known only for a line added here. */
  not_food?: boolean;
  /** Unknown (not sent by the online views): ask the server when needed. */
  sizes: FoodSize[] | null;
  /** Removed, or merged into another ingredient: kept so old lines still show a name, but
   * never offered in the add box (as the server's search). Sent by "changes since". */
  removed?: boolean;
  merged_into_id?: number | null;
}

export interface ShopRow {
  id: number;
  name: string;
  position: number;
  aisle_order: string[] | null;
}

export interface PlaceRow {
  id: number;
  name: string;
  kind: string;
  /** 0.10.0: Kitchen or Home (an older server leaves it out). */
  area?: 'kitchen' | 'home';
  position: number;
}

export interface ShoppingCopy {
  cursor: number;
  lists: ListRow[];
  items: ListItem[];
  notes: Note[];
  questions: Question[];
  foods: ShopFood[];
  shops: ShopRow[];
  places: PlaceRow[];
  /** Logins in the household. null when this server can't say yet. */
  people: Person[] | null;
  /** Items taken off the list, from tombstones the server sent: where they were and who. */
  removed: Record<string, Removed>;
  /** The aisle names, as the server words them. */
  aisles?: AisleRow[];
}

export interface AisleRow {
  key: string;
  name: string;
}

export interface Removed {
  food_id: number;
  shop_id: number | null;
  /** "Wren", or "Your other phone" (sync-protocol 5.5). */
  removed_by: string | null;
}

/** An item the server says is gone: `deleted: true` plus where it was. */
export interface Tombstone {
  id: string;
  list_id: string;
  deleted: true;
  version: number;
  food_id: number;
  shop_id: number | null;
  removed_by: string | null;
}

/** GET /shopping/sync, and the `changes` of a batch answer (sync-protocol 5.5). */
export interface ChangesAnswer {
  cursor: number;
  reset: boolean;
  lists: (ListRow & { version?: number })[];
  items: (ListItem | Tombstone)[];
  notes: Note[];
  questions: Question[];
  foods: (ShopFood & { removed?: boolean; merged_into_id?: number | null })[];
  shops: ShopRow[];
  places: PlaceRow[];
  people: Person[];
  aisles?: AisleRow[];
}
