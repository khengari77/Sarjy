<script lang="ts">
  import HelpDialog from './HelpDialog.svelte';
  import { helpOpen, setHelpOpen } from './helpOpen.svelte';

  let { dir = 'ltr' }: { dir?: 'ltr' | 'rtl' } = $props();

  // The header is inert while the dialog is open, so the dialog must live outside it.
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }
</script>

<button
  type="button"
  class="icon-button help-button"
  aria-label={dir === 'rtl' ? 'مساعدة: ماذا يمكنك أن تقول' : 'Help: what you can say'}
  aria-haspopup="dialog"
  aria-expanded={helpOpen()}
  onclick={() => setHelpOpen(true)}
>
  <span aria-hidden="true">?</span>
</button>

<div use:portal><HelpDialog {dir} /></div>
