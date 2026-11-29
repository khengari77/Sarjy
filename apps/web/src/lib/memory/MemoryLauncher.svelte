<script lang="ts">
  interface Props {
    open?: boolean;
    dir?: 'ltr' | 'rtl';
    /** Exposes the button so the dialog can restore focus to it. */
    element?: HTMLButtonElement | null;
  }

  let { open = $bindable(false), dir = 'ltr', element = $bindable<HTMLButtonElement | null>(null) }: Props = $props();

  function activate() {
    open = true;
  }
</script>

<button
  bind:this={element}
  class="icon-button memory-button"
  aria-label={dir === 'rtl' ? 'الذاكرة' : 'Memory'}
  aria-haspopup="dialog"
  aria-expanded={open}
  onclick={activate}
>
  <span aria-hidden="true">◈</span>
  <span class="memory-button-label" aria-hidden="true">Memory</span>
</button>
