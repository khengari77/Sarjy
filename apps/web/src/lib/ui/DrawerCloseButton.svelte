<script lang="ts">
  import { getContext } from 'svelte';
  import CloseButton from './CloseButton.svelte';
  import { DRAWER_CLOSE_CONTEXT, type ClosePanel } from './drawerCloseContext';

  /**
   * The overlay drawer's close control. It is rendered first in each drawer so
   * it becomes the first focusable element; docked panels hide it because the
   * header toggle already owns closing. The shell supplies the one close
   * implementation, so this renders only inside the shell.
   */
  let { panel }: { panel: 'left' | 'right' } = $props();
  const closePanel = getContext<ClosePanel | undefined>(DRAWER_CLOSE_CONTEXT);
</script>

{#if closePanel}
  <CloseButton class="drawer-close" onclick={() => closePanel(panel)} />
{/if}

<style>
  :global(.icon-button.drawer-close) {
    align-self: flex-end;
  }

  @media (min-width: 1200px) {
    :global(.icon-button.drawer-close) {
      display: none;
    }
  }
</style>
