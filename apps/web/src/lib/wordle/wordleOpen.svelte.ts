/**
 * The rail entry and the stage-level game are separate components: the entry
 * only asks for the dialog to open, while the game (and its voice bridge) stays
 * mounted outside the rail so a closed or inert drawer can never hide it.
 */
let openRequests = $state(0);
let dialogOpen = $state(false);
let opener: HTMLElement | null = null;

export function requestWordleOpen(element?: HTMLElement) {
  opener = element ?? null;
  openRequests += 1;
}

/** The control that asked for the dialog, so close can return focus to it. */
export function wordleOpener() {
  return opener;
}

export function clearWordleOpener() {
  opener = null;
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
