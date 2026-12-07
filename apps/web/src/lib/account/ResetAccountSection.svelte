<script lang="ts">
  import { loadUsage, nearLimit, usageText, type Usage } from '../chat/usage';
  import ResetAccountDialog from './ResetAccountDialog.svelte';
  import { resetAccount } from './reset';

  let { live }: { live: boolean } = $props();

  let open = $state(false);
  let busy = $state(false);
  let error = $state('');
  let trigger = $state<HTMLButtonElement | null>(null);

  // The Account block is the last in Settings: usage, then Reset account. Mounted each time the Settings tab opens,
  // so the usage refreshes on open.
  let usage = $state<Usage | null>(null);
  $effect(() => {
    let cancelled = false;
    void loadUsage().then((value) => {
      if (!cancelled) usage = value;
    });
    return () => {
      cancelled = true;
    };
  });

  async function reset() {
    busy = true;
    error = await resetAccount();
    busy = false;
    // A fresh page load is the new account: empty history, default settings, a new conversation.
    if (!error) globalThis.location?.reload();
  }
</script>

<div class="reset-setting">
  <section class="panel-block reset-block">
    <h2 class="section-label">Account</h2>
    {#if usage?.enabled}
      <div class="usage-block">
        <span class="field-label" id="usage-label">Usage</span>
        <meter
          class="usage-meter"
          min="0"
          max="100"
          high={80}
          value={usage.percent_used}
          aria-labelledby="usage-label"
          aria-describedby="usage-text"
        ></meter>
        <small class="muted-text" id="usage-text">{usageText(usage)}</small>
        {#if nearLimit(usage)}
          <p class="voice-error" role="status">You're close to your limit.</p>
        {/if}
      </div>
    {/if}
    <small class="muted-text">Reset deletes all your chats, memories, settings and games. You stay signed in.</small>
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

  .usage-block {
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }

  .usage-meter {
    width: 100%;
    height: 8px;
    border-radius: var(--radius-pill);
    background: var(--surface-elevated);
    border: 1px solid var(--border-subtle);
    accent-color: var(--accent);
  }
</style>
