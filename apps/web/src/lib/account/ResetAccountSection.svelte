<script lang="ts">
  import ResetAccountDialog from './ResetAccountDialog.svelte';
  import { resetAccount } from './reset';

  let { live }: { live: boolean } = $props();

  let open = $state(false);
  let busy = $state(false);
  let error = $state('');
  let trigger = $state<HTMLButtonElement | null>(null);

  async function reset() {
    busy = true;
    error = await resetAccount();
    busy = false;
    // A fresh page load is the new account: empty history, default settings, a new conversation.
    if (!error) globalThis.location?.reload();
  }
</script>

<div class="reset-setting">
  <section class="panel-block">
    <h2 class="section-label">Reset account</h2>
    <small class="muted-text">
      Deletes all your conversations, memories, settings and games. You stay signed in.
    </small>
    <button
      type="button"
      class="danger-button"
      bind:this={trigger}
      disabled={live}
      onclick={() => {
        error = '';
        open = true;
      }}
    >
      Reset account…
    </button>
    {#if live}<small class="muted-text">End the call first.</small>{/if}
  </section>
</div>

{#if open}
  <ResetAccountDialog {busy} {error} {trigger} onreset={reset} oncancel={() => (open = false)} />
{/if}

<style>
  /* Same inset as Tone and the voice settings, so the three Settings groups line up. */
  .reset-setting {
    padding: 0 var(--space-lg) var(--space-lg);
  }

  .reset-setting .danger-button {
    align-self: flex-start;
  }
</style>
