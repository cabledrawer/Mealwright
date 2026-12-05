// How many Home items are running low: the number beside Household in the sidebar (mockup
// Dark-Household10-Desktop). The Household page sets it from its own answer; the sidebar
// asks for it when it opens and after a change.

import { getPantry } from './client/stock';

class HouseholdLow {
  count = $state(0);

  async refresh(): Promise<void> {
    try {
      this.count = (await getPantry('running_low', '', 'home')).counts.running_low;
    } catch {
      // The number is a hint: leave the last one on screen.
    }
  }
}

export const householdLow = new HouseholdLow();
