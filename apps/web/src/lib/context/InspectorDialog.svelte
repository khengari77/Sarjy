<script lang="ts">
  import { tick } from 'svelte';
  import '../memory/memory.css';
  import { wrapTab } from '../ui/drawerFocus';
  import CloseButton from '../ui/CloseButton.svelte';
  import BlockBar from './BlockBar.svelte';
  import BlockCard from './BlockCard.svelte';
  import { humanReason, type TurnContext } from './context';
  import { contextWords } from './copy';
  import { groupBlocks } from './inspector';

  interface Props {
    data: TurnContext;
    returnFocus?: HTMLElement | null;
    onclose: () => void;
  }

  let { data, returnFocus = null, onclose }: Props = $props();
  const words = $derived(contextWords());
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
    tabindex="-1"
    bind:this={dialog}
    {onkeydown}
  >
    <div class="memory-popup-head">
      <h2 id="inspector-title">{words.inspectorTitle}</h2>
      <CloseButton label={words.close} bind:element={closeButton} onclick={onclose} />
    </div>
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <div class="body" role="region" aria-label={words.inspectorTitle} tabindex="0">
      <BlockBar {data} />
      {#each blocks as entry (entry.block)}
        <BlockCard {entry} {data} />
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
      <details class="technical">
        <summary>{words.technical}</summary>
        <footer>
          <span>{words.fingerprint}: <code>{fingerprint}</code></span>
          <button type="button" class="pill-sm copy" onclick={copyFingerprint}
            >{copied ? words.copied : words.copy}</button
          >
        </footer>
      </details>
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
    font-size: var(--text-md);
  }
  .note p,
  .note ul {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--text-muted);
  }
  .note ul {
    padding-inline-start: 18px;
  }
  .technical summary {
    width: fit-content;
    font-size: var(--text-xs);
    color: var(--text-muted);
    cursor: pointer;
  }
  /* A finger needs the full 44px target. */
  @media (pointer: coarse) {
    .technical summary {
      display: list-item;
      min-height: var(--min-tap-target);
      padding-block: var(--space-sm);
    }
  }
  footer {
    margin-top: 8px;
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
    font-size: var(--text-xs);
    color: var(--text-muted);
  }
</style>
