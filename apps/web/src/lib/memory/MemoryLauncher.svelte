<script lang="ts">
  import Memory from '../ui/icons/Memory.svelte';
  interface Props {
    open?: boolean;
    /** Exposes the button so the dialog can restore focus to it. */
    element?: HTMLButtonElement | null;
  }

  let { open = $bindable(false), element = $bindable<HTMLButtonElement | null>(null) }: Props = $props();

  function activate() {
    open = true;
  }
</script>

<button
  bind:this={element}
  class="icon-button memory-button"
  aria-label="Memory"
  aria-haspopup="dialog"
  aria-expanded={open}
  onclick={activate}
>
  <Memory />
  <span class="memory-button-label" aria-hidden="true">Memory</span>
</button>
