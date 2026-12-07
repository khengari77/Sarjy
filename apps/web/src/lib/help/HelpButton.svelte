<script lang="ts">
  import Help from '../ui/icons/Help.svelte';
  import HelpDialog from './HelpDialog.svelte';
  import { helpOpen, setHelpOpen } from './helpOpen.svelte';

  // The header is inert while the dialog is open, so the dialog must live outside it.
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }
</script>

<button
  type="button"
  class="icon-button help-button"
  aria-label="Help: what you can say"
  aria-haspopup="dialog"
  aria-expanded={helpOpen()}
  onclick={() => setHelpOpen(true)}
>
  <Help />
</button>

<div use:portal><HelpDialog /></div>
