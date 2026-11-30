/** Whether the help pop-up is open. Shared so the shell can make the page behind it inert. */
const state = $state({ open: false });

export const helpOpen = () => state.open;
export const setHelpOpen = (open: boolean) => {
  state.open = open;
};
