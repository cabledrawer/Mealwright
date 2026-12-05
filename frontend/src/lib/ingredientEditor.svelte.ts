// The one ingredient editor, opened from anywhere (spec: "Tap any ingredient anywhere
// ... to open the same editor"): a recipe's ingredient list, a pantry item, a
// shopping-list item, Import review. Call ingredientEditor.open(foodId); the app
// layout shows it as a sheet on phones and a side panel on desktop.

class IngredientEditorState {
  /** The food being edited, or null when the editor is closed. */
  foodId = $state<number | null>(null);

  /** The opener knew this item is Not food (its row said so): the heading and label say "Item"
   *  from the first moment, before the editor has loaded. */
  notFoodHint = $state(false);

  open(foodId: number, notFood = false): void {
    this.foodId = foodId;
    this.notFoodHint = notFood;
  }

  close(): void {
    this.foodId = null;
    this.notFoodHint = false;
  }
}

export const ingredientEditor = new IngredientEditorState();
