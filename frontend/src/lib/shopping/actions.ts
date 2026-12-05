// The Shopping actions, shaped as in docs/dev/sync-protocol.md section 4.2. Every Shopping
// write is one of these, and goes through ONE function, sendAction(action) in sync.svelte.ts:
// into the offline queue first, then to POST /shopping/actions in batches (section 11.3).

import { newChangeId } from '#lib/changeId.js';
import { deviceId } from '#lib/offline/device.js';
import type { Change } from '#lib/client/types.js';
import type { ChangesAnswer } from './types';

export interface ActionBase {
  /** Phone-made ID. Sent again, it is never applied twice. */
  id: string;
  made_at: string;
  /** The counter number this device had seen when it made the action. */
  seen: number;
}

export type ActionFields =
  | { kind: 'create_list'; list_id: string; name: string }
  | { kind: 'rename_list'; list_id: string; name: string }
  | { kind: 'remove_list'; list_id: string }
  | {
      kind: 'add';
      list_id: string;
      item_id: string;
      /** An existing ingredient, or: */
      food_id?: number;
      /** a brand-new one from the add box, with the packet sizes chosen (sync-protocol 4.4). */
      new_food?: {
        name: string;
        counted_as: 'weight' | 'volume' | 'count';
        staple: boolean;
        /** The Not food tick (0.10.0); left out when not ticked, so an older server still reads it. */
        not_food?: boolean;
        sizes?: { name: string; amount: number }[];
      };
      amount?: number | null;
      size_id?: number | null;
      shop_id?: number | null;
      /** "Add as bought": its own line, never joined into one still to buy (sync-protocol 4.2). */
      as_bought?: boolean;
    }
  | { kind: 'set_amount'; item_id: string; amount: number; size_id?: number | null }
  | { kind: 'delete'; item_id: string }
  /** Move an unticked line to a shop (null = Any shop) on a list (sync protocol 4.2, M-1 to M-8). */
  | { kind: 'move'; item_id: string; list_id: string; shop_id: number | null }
  /** A purchase. `amount` and `size_id` are what the phone's line showed (left out when it showed
   *  none): that is what goes into the pantry, even if the line has grown since (RF2 Sh1). */
  | { kind: 'tick'; item_id: string; amount?: number; size_id?: number | null }
  /** "Already have it": what is at home goes into the pantry as found, not bought. */
  | {
      kind: 'found_at_home';
      item_id: string;
      amount: number;
      size_id?: number | null;
      place_id?: number | null;
    }
  | { kind: 'untick'; item_id: string; tick_ids: string[] }
  | { kind: 'put_away'; item_id: string; place_id: number; tick_ids: string[]; use_by?: string }
  | {
      kind: 'different_pack';
      item_id: string;
      tick_id: string;
      count: number;
      pack: number;
      size_id?: number | null;
    }
  | { kind: 'clear_ticked'; list_id: string; item_ids: string[] }
  | { kind: 'answer_double_tick'; question_id: number; answer: 'two' | 'one' }
  | { kind: 'dismiss_note'; note_id: number }
  | { kind: 'undo'; undoes: string };

export type Action = ActionBase & ActionFields;

/** What the server said about one action (section 5.4). */
export interface ActionResult {
  status: 'applied' | 'merged' | 'ignored' | 'refused';
  reason?: string | null;
  message?: string | null;
  /** The item an add joined or made. */
  item_id?: string | null;
  /** The ingredient an add with `new_food` used or made. */
  food_id?: number | null;
  change?: Change | null;
  /** The server had this change already (sent before, the answer lost): the same answer
   *  again (sync protocol 5.3). */
  repeat?: boolean;
  /** The changes since the batch's `since`, read after the action (5.5). */
  changes?: ChangesAnswer;
}

/** What makeAction needs to know: the counter number the copy is at. */
export interface SendContext {
  cursor(): number;
}

let context: SendContext = { cursor: () => 0 };

export function setSendContext(next: SendContext): void {
  context = next;
}

/** Fill in the envelope fields of an action. */
export function makeAction<F extends ActionFields>(fields: F, id: string = newChangeId()) {
  return {
    id,
    made_at: new Date().toISOString(),
    seen: context.cursor(),
    ...fields
  } as ActionBase & F;
}

// --- This device ---------------------------------------------------------------------------------

/** A random ID kept on this device (sync-protocol 11.8), in the phone database. */
export { deviceId };
