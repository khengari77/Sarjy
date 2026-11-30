<script lang="ts">
  import { tick } from 'svelte';
  import '../memory/memory.css';
  import { wrapTab } from '../ui/drawerFocus';
  import BlockBar from './BlockBar.svelte';
  import BlockCard from './BlockCard.svelte';
  import { humanReason, type TurnContext } from './context';
  import { contextWords } from './copy';
  import { groupBlocks } from './inspector';

  interface Props {
    data: TurnContext;
    arabic?: boolean;
    returnFocus?: HTMLElement | null;
    onclose: () => void;
  }

  let { data, arabic = false, returnFocus = null, onclose }: Props = $props();
  const words = $derived(contextWords(arabic));
  const blocks = $derived(groupBlocks(data));
  const fingerprint = $derived(data.prompt_sha256.slice(0, 12));

  let dialog = $state<HTMLElement | null>(null);
  let closeButton = $state<HTMLButtonElement | null>(null);
  let copied = $state(false);

  $effect(() => {
    void tick().then(() => closeButton?.focus({ preventScroll: true }));
    const target = returnFocus;
    return () => {
      void tick().then(() => {
        if (target?.isConnected) target.focus({ preventScroll: true });
      });
    };
  });

  async function copyFingerprint() {
    try {
      if (!navigator.clipboard) return;
      await navigator.clipboard.writeText(fingerprint);
      copied = true;
    } catch {
      copied = false;
    }
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      onclose();
    } else if (event.key === 'Tab') {
      event.stopPropagation();
      if (dialog) wrapTab(event, [dialog]);
    }
  }
</script>

<div
  class="memory-popup-scrim"
  role="presentation"
  onclick={(event) => {
    if (event.target === event.currentTarget) onclose();
  }}
>
  <div
    class="memory-popup"
    role="dialog"
    aria-modal="true"
    aria-labelledby="inspector-title"
    dir={arabic ? 'rtl' : 'ltr'}
    tabindex="-1"
    bind:this={dialog}
    {onkeydown}
  >
    <div class="memory-popup-head">
      <h2 id="inspector-title">{words.inspectorTitle}</h2>
      <button
        type="button"
        class="memory-popup-close"
        aria-label={words.close}
        bind:this={closeButton}
        onclick={onclose}
      >
        <span aria-hidden="true">×</span>
      </button>
    </div>
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div class="body" role="region" aria-label={words.inspectorTitle} tabindex="0">
      <BlockBar {data} {arabic} />
      {#each blocks as entry (entry.block)}
        <BlockCard {entry} {data} {arabic} />
      {/each}
      <section class="note">
        <h3>{words.currentMessage}</h3>
        <p>{words.currentMessageNote}</p>
      </section>
      {#if data.excluded.length}
        <section class="note">
          <h3>{words.leftOut}</h3>
          <ul>
            {#each data.excluded as item (item.id)}
              <li>{humanReason(item.reason)}</li>
            {/each}
          </ul>
        </section>
      {/if}
      <footer>
        <span>{words.fingerprint}: <code>{fingerprint}</code></span>
        <button type="button" class="copy" onclick={copyFingerprint}>{copied ? words.copied : words.copy}</button>
      </footer>
    </div>
  </div>
</div>

<style>
  .body {
    display: grid;
    gap: 12px;
    padding: 16px 20px 20px;
    overflow-y: auto;
  }
  .note h3 {
    margin: 0 0 6px;
    font-size: 14px;
  }
  .note p,
  .note ul {
    margin: 0;
    font-size: 13px;
    color: var(--text-muted);
  }
  .note ul {
    padding-inline-start: 18px;
  }
  footer {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    font-size: 12px;
    color: var(--text-muted);
  }
  .copy {
    font: inherit;
    min-height: 32px;
    padding: 4px 10px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-primary);
    cursor: pointer;
  }
</style>
