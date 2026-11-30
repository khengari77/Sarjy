<script lang="ts">
  import { tick } from 'svelte';
  import { wrapTab } from '../ui/drawerFocus';
  import { helpOpen, setHelpOpen } from './helpOpen.svelte';
  import { helpSections } from './helpSections';
  import '../memory/memory.css';
  import './help.css';

  let { dir = 'ltr' }: { dir?: 'ltr' | 'rtl' } = $props();
  const open = $derived(helpOpen());
  const onclose = () => setHelpOpen(false);

  const arabic = $derived(dir === 'rtl');
  const sections = $derived(helpSections(arabic));
  let dialog = $state<HTMLElement | null>(null);
  let closeButton = $state<HTMLButtonElement | null>(null);

  $effect(() => {
    if (!open) return;
    void tick().then(() => closeButton?.focus({ preventScroll: true }));
  });

  $effect(() => {
    if (!open) return;
    // The opener is whatever held focus when the dialog opened (the ? button).
    const target = document.activeElement as HTMLElement | null;
    return () => {
      void tick().then(() => {
        if (target?.isConnected) target.focus({ preventScroll: true });
      });
    };
  });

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

{#if open}
  <div
    class="memory-popup-scrim"
    role="presentation"
    onclick={(event) => {
      if (event.target === event.currentTarget) onclose();
    }}
  >
    <div
      class="memory-popup help-popup"
      role="dialog"
      aria-modal="true"
      aria-labelledby="help-popup-title"
      id="help-popup"
      {dir}
      tabindex="-1"
      bind:this={dialog}
      {onkeydown}
    >
      <div class="memory-popup-head">
        <h2 id="help-popup-title">{arabic ? 'ماذا يمكنك أن تقول' : 'What you can say'}</h2>
        <button
          type="button"
          class="memory-popup-close"
          aria-label={arabic ? 'إغلاق المساعدة' : 'Close help'}
          bind:this={closeButton}
          onclick={onclose}
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="memory-popup-body help-body" role="region" aria-label="Commands" tabindex="0">
        <p class="help-note" lang="en" dir="ltr">
          Say these as whole sentences. Plain conversation never triggers a command.
        </p>
        {#each sections as section (section.id)}
          <section class="help-section" aria-labelledby={`help-${section.id}`}>
            <h3 id={`help-${section.id}`}>{section.label}</h3>
            <ul lang="en" dir="ltr">
              {#each section.phrases as phrase (phrase)}
                <li>&ldquo;{phrase}&rdquo;</li>
              {/each}
            </ul>
          </section>
        {/each}
      </div>
    </div>
  </div>
{/if}
