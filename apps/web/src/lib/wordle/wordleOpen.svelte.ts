/**
 * The rail entry and the stage-level game are separate components: the entry
 * only asks for the dialog to open, while the game (and its voice bridge) stays
 * mounted outside the rail so a closed or inert drawer can never hide it.
 */
let openRequests = $state(0);
let dialogOpen = $state(false);

export function requestWordleOpen() {
  openRequests += 1;
}

export function wordleOpenRequests() {
  return openRequests;
}

export function setWordleDialogOpen(value: boolean) {
  dialogOpen = value;
}

/** Used by the shell to yield Escape to the open Wordle dialog. */
export function wordleDialogOpen() {
  return dialogOpen;
}
